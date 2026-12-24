import json
import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.safe_eval import safe_eval

from .variable import get_initial_environ

_logger = logging.getLogger(__name__)


class OsEnvConversionError(ValidationError):
    """Raised by a conversion script to report a clean error message."""


# To search ref('module.xml_id') or ref("module.xml_id")
_REF_PATTERN = re.compile(r"""^ref\(\s*['"](.+?)['"]\s*\)$""")

# Help text of the conversion script
DEFAULT_CONVERSION_HEADER_HELP = """Python script run on the raw environment value.
The script must set `result` if Resource ID is set.
If not, `result` should not.

Variables:
  value       : raw environment string (str)
  result      : value to write on the field (must be set by the script if Resource ID is set)
  env         : Odoo environment
  model       : recordset of the target model (env[res_model])
  record      : target record (the one behind Resource ID)
  field       : ir.model.fields record of the target field

Helpers:
  ref(value), to_date(value), to_datetime(value), json_loads(value)

Exception:
  raise ConversionError("message") : stops the conversion with a clean message"""

# Default conversion script per field type
DEFAULT_CONVERSION = {
    "char": "result = value",
    "text": "result = value",
    "html": "result = value",
    "selection": "result = value",
    "reference": "result = value",
    "boolean": "\n".join(
        [
            "value = value.strip()",
            "result = value.lower() in ('1', 'true', 'yes', 'on', 'y') if value else None",
        ]
    ),
    "integer": "\n".join(
        [
            "value = value.strip()",
            "result = int(value) if value else None",
        ]
    ),
    "many2one": "\n".join(
        [
            "value = value.strip()",
            "result = ref(value) if value else None",
        ]
    ),
    "many2one_reference": "\n".join(
        [
            "value = value.strip()",
            "result = int(value) if value else None",
        ]
    ),
    "float": "\n".join(
        [
            "value = value.strip()",
            "result = float(value) if value else None",
        ]
    ),
    "monetary": "\n".join(
        [
            "value = value.strip()",
            "result = float(value) if value else None",
        ]
    ),
    "date": "\n".join(
        [
            "value = value.strip()",
            "result = to_date(value) if value else None",
        ]
    ),
    "datetime": "\n".join(
        [
            "value = value.strip()",
            "result = to_datetime(value) if value else None",
        ]
    ),
    "json": "\n".join(
        [
            "value = value.strip()",
            "result = json_loads(value) if value else None",
        ]
    ),
    "properties": "\n".join(
        [
            "value = value.strip()",
            "result = json_loads(value) if value else None",
        ]
    ),
    "many2many": "\n".join(
        [
            "value = value.strip()",
            "result = [(6, 0, [ref(v.strip()) for v in value.split(',') if v.strip()])] if value else None",  # noqa E501
        ]
    ),
    "one2many": "\n".join(
        [
            "value = value.strip()",
            "result = [(6, 0, [ref(v.strip()) for v in value.split(',') if v.strip()])] if value else None",  # noqa E501
        ]
    ),
}

SUPPORTED_TTYPES = tuple(DEFAULT_CONVERSION)


def _default_script(ttype):
    """Default conversion script of a field type: the help as comments, then the code."""
    code = DEFAULT_CONVERSION.get(ttype)
    header = "\n".join(
        ("# " + line).rstrip() for line in DEFAULT_CONVERSION_HEADER_HELP.splitlines()
    )
    if not code:
        return header + "\n"
    return header + "\n" + code + "\n"


def _get_id_from_ref(env, field, value):
    """Id of a related record, given as an integer, an XML id or ref('module.xml_id')."""
    if value.isdigit():
        return int(value)
    match = _REF_PATTERN.match(value)
    if match:
        value = match.group(1)
    record = env.ref(value, raise_if_not_found=False)
    if not record or record._name != field.relation:
        raise ValueError(f"no {field.relation} record with external id {value!r}")
    return record.id


class variable_mapping(models.Model):
    _name = "os_env.variable_mapping"
    _description = "OS Environment Variable Mapping"
    _table = "os_env_variable_mapping"
    _order = "sequence asc, id asc"

    _unique_mapping = models.Constraint(
        "UNIQUE(variable_id, res_model_id, res_id, field_id)", "Mapping must be unique!"
    )

    _check_res_id = models.Constraint(
        """
            CHECK(
                (
                    res_id != 0
                    AND field_id IS NOT NULL
                )
                OR (
                    res_id = 0
                    AND field_id IS NULL
                )
            )
        """,
        "Field and Resource ID must be both used or both unused",
    )

    _check_apply_error = models.Constraint(
        """
            CHECK(
                (
                    last_apply_error_date IS NOT NULL
                    AND last_apply_error_message IS NOT NULL
                )
                OR (
                    last_apply_error_date IS NULL
                    AND last_apply_error_message IS NULL
                )
            )
        """,
        "Apply error malformated!",
    )

    @api.depends("variable_id", "res_model_id", "res_id", "field_id")
    def _compute_display_name(self):
        for record in self:
            record.display_name = "%s -> %s%s" % (
                record.variable_id.display_name,
                record.res_model_id.model,
                "(%d).%s" % (record.res_id, record.field_id.name) if record.res_id else "",
            )

    def _register_hook(self):
        super()._register_hook()
        self.search([]).apply()

    active = fields.Boolean(
        string="Active",
        default=True,
    )

    sequence = fields.Integer(
        string="Sequence",
        default=1,
    )

    variable_id = fields.Many2one(
        string="Parent",
        comodel_name="os_env.variable",
        ondelete="cascade",
        required=True,
    )

    variable_active = fields.Boolean(
        string="Active",
        related="variable_id.active",
        readonly=True,
    )

    res_model_id = fields.Many2one(
        string="Resource Model",
        comodel_name="ir.model",
        ondelete="cascade",
        required=True,
    )

    @api.onchange("res_model_id")
    def _onchange_res_model_id(self):
        for record in self:
            record.field_id = False

    res_model = fields.Char(
        string="Resource Model Name",
        related="res_model_id.model",
        readonly=True,
    )

    res_id = fields.Many2oneReference(
        string="Resource ID",
        model_field="res_model",
    )

    @api.onchange("res_id")
    def _onchange_res_id(self):
        for record in self:
            if not record.res_id:
                record.field_id = False

    field_id = fields.Many2one(
        string="Field",
        comodel_name="ir.model.fields",
        ondelete="cascade",
        domain="[('model_id', '=', res_model_id)]",
    )

    @api.onchange("field_id")
    def _onchange_field_id(self):
        defaults = {_default_script(ttype) for ttype in DEFAULT_CONVERSION}
        defaults.add(_default_script(False))
        for record in self:
            if not record.conversion_script or record.conversion_script in defaults:
                record.conversion_script = _default_script(record.field_id.ttype)

    conversion_script = fields.Text(
        string="Conversion Script",
        help=DEFAULT_CONVERSION_HEADER_HELP,
        default=_default_script(False),
        required=True,
    )

    default_conversion_script = fields.Text(
        string="Default Conversion Script",
        compute="_compute_default_conversion_script",
    )

    @api.depends("field_id")
    def _compute_default_conversion_script(self):
        for record in self:
            record.default_conversion_script = _default_script(record.field_id.ttype)

    default_value = fields.Char(
        string="Default Value",
        help="Used when the environment variable is not defined on the server.",
    )

    last_apply_success_date = fields.Datetime(
        string="Last Success Application",
        readonly=True,
    )

    last_apply_error_date = fields.Datetime(
        string="Last Application Error",
        readonly=True,
    )

    last_apply_error_message = fields.Char(
        string="Last Application Error Message",
        readonly=True,
    )

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("conversion_script") and self.env.context.get(
                "add_conversion_script_comment"
            ):
                vals["conversion_script"] = _default_script(False) + vals.get("conversion_script")
            if vals.get("field_id") and not vals.get("conversion_script"):
                ttype = self.env["ir.model.fields"].browse(vals["field_id"]).ttype
                vals["conversion_script"] = _default_script(ttype)
        records = super().create(vals_list)
        records.apply()
        return records

    def write(self, vals):
        if vals.get("conversion_script") and self.env.context.get("add_conversion_script_comment"):
            vals["conversion_script"] = _default_script(False) + vals.get("conversion_script")
        res = super().write(vals)
        self.apply()
        return res

    def apply(self):
        now = fields.Datetime.now()
        environ = get_initial_environ()
        for record in self.filtered_domain(
            [
                ("variable_id.active", "=", True),
                ("active", "=", True),
                ("variable_id", "!=", False),
                ("res_model_id", "!=", False),
            ]
        ):
            try:
                with self.env.cr.savepoint():
                    # Execute the conversion code
                    key = record.variable_id.key
                    if key not in environ and not record.default_value:
                        raise UserError(
                            _(
                                'Environment variable "%s" is not defined on the server '
                                "and the mapping has no default value.",
                                key,
                            )
                        )
                    raw = environ.get(key, record.default_value)
                    try:
                        namespace = {
                            "value": raw,
                            "result": None,
                            "env": self.env,
                            "model": self.env[record.res_model],
                            "record": (
                                self.env[record.res_model].browse(record.res_id)
                                if record.res_id
                                else self.env[record.res_model]
                            ),
                            "field": record.field_id,
                            "ConversionError": OsEnvConversionError,
                            # Default argument binds the field of this iteration (loop variable).
                            "ref": lambda ref, field=record.field_id: _get_id_from_ref(
                                self.env,
                                field,
                                str(ref).strip(),
                            ),
                            "to_date": fields.Date.to_date,
                            "to_datetime": fields.Datetime.to_datetime,
                            "json_loads": json.loads,
                        }
                        safe_eval(record.conversion_script, namespace, mode="exec")
                    except (ValueError, TypeError) as e:
                        # Don't leak a secret value from raw value nor from exception text.
                        secret = record.variable_id.is_value_secret
                        raise ValidationError(
                            _(
                                'Invalid value "%(value)s" for field "%(field)s" (type %(type)s): %(error)s',  # noqa E501
                                value="********" if secret else raw,
                                field=record.field_id.name,
                                type=record.field_id.ttype,
                                error=type(e).__name__ if secret else e,
                            )
                        ) from e

                    # Check the result
                    if namespace["result"] is None and record.res_id:
                        raise UserError(_('No "result" set in the script.'))

                    if namespace["result"] is not None and not record.res_id:
                        raise UserError(_('"result" must not be set when no record is linked.'))

                    # Get and update the record
                    if record.res_id:
                        target = self.env[record.res_model].browse(record.res_id).exists()
                        if not target:
                            raise ValidationError(
                                _(
                                    "%s(%s) does not exist.",
                                    record.res_model,
                                    record.res_id,
                                )
                            )

                        target.write(
                            {
                                record.field_id.name: namespace["result"],
                            }
                        )

                    # Flag apply as success
                    super(variable_mapping, record).write(
                        {
                            "last_apply_success_date": now,
                            "last_apply_error_date": False,
                            "last_apply_error_message": False,
                        }
                    )

            except Exception as e:
                # Flag apply as error
                super(variable_mapping, record).write(
                    {
                        "last_apply_error_date": now,
                        "last_apply_error_message": str(e),
                    }
                )

    def action_apply(self):
        archived_parent_records = self.filtered_domain([("variable_id.active", "=", False)])
        if archived_parent_records:
            raise ValidationError(
                _(
                    'Cannot apply archived OS environment variable(s) "%s".',
                    '", "'.join(archived_parent_records.mapped("variable_id.display_name")),
                )
            )
        archived_records = self.filtered_domain([("active", "=", False)])
        if archived_records:
            raise ValidationError(
                _(
                    'Cannot apply archived OS environment variable mapping(s) "%s".',
                    '", "'.join(archived_records.mapped("display_name")),
                )
            )
        self.apply()
        for record in self:
            if record.last_apply_error_date:
                return {
                    "type": "ir.actions.client",
                    "tag": "display_notification",
                    "params": {
                        "title": _("Error"),
                        "message": _("Some mapping application(s) failed"),
                        "type": "danger",
                        "sticky": True,
                    },
                }

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Success"),
                "message": _("Applied successfully."),
                "type": "success",
                "sticky": False,
            },
        }

    @api.constrains("res_model_id", "field_id")
    def _check_field(self):
        for record in self.filtered_domain(
            [("res_model_id", "!=", False), ("field_id", "!=", False)]
        ):
            if record.field_id.model_id.id != record.res_model_id.id:
                raise ValidationError(
                    _(
                        'Field "%s" does not belong to model "%s".',
                        record.field_id.name,
                        record.res_model_id.name,
                    )
                )

            if record.field_id.ttype not in SUPPORTED_TTYPES:
                raise ValidationError(
                    _(
                        "Field '%s' is not a valid field type for OS Environment Mapping. "
                        "Supported types are: %s.",
                        record.field_id.name,
                        ", ".join(SUPPORTED_TTYPES),
                    )
                )
