import json
import logging
import os
import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.safe_eval import safe_eval

_logger = logging.getLogger(__name__)


class OsEnvConversionError(ValidationError):
    """Raised by a conversion script to report a clean error message."""


# To search ref('module.xml_id') or ref("module.xml_id")
_REF_PATTERN = re.compile(r"""^ref\(\s*['"](.+?)['"]\s*\)$""")

# Help text of the conversion script
DEFAULT_CONVERSION_HEADER_HELP = """Python script run on the raw environment value.
The script must set `result`.

Variables:
  value       : raw environment string (str)
  result      : value to write on the field (must be set by the script)
  env         : Odoo environment
  model       : recordset of the target model (env[res_model])
  record      : target record (the one behind res_id)
  field       : ir.model.fields record of the target field

Helpers:
  ref(value), to_date(value), to_datetime(value), json_loads(value)

Exception:
  ConversionError("message") : stops the conversion with a clean message"""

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
    if not code:
        return ""
    header = "\n".join(
        ("# " + line).rstrip() for line in DEFAULT_CONVERSION_HEADER_HELP.splitlines()
    )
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


class os_env_use(models.Model):
    _name = "os_env.os_env_use"
    _description = "OS Environment Variable Use"
    _table = "os_env_use"
    _order = "os_env_id, res_model_id, res_id, field_id"

    _unique_use = models.Constraint(
        "UNIQUE(os_env_id, res_model_id, res_id, field_id)", "Use must be unique!"
    )

    @api.depends("os_env_id", "res_model_id", "res_id", "field_id")
    def _compute_display_name(self):
        for record in self:
            record.display_name = "%s -> %s(%d).%s" % (
                record.os_env_id.display_name,
                record.res_model_id.model,
                record.res_id,
                record.field_id.name,
            )

    def _register_hook(self):
        super()._register_hook()
        try:
            with self.env.cr.savepoint():
                self.search([]).apply()
        except Exception:
            _logger.exception("OS environment: failed to apply variables at startup")

    os_env_id = fields.Many2one(
        string="OS Environment",
        comodel_name="os_env.os_env",
        ondelete="cascade",
        required=True,
    )

    res_model_id = fields.Many2one(
        string="Resource Model",
        comodel_name="ir.model",
        ondelete="cascade",
        required=True,
    )

    res_model = fields.Char(
        string="Resource Model Name",
        related="res_model_id.model",
        readonly=True,
    )

    res_id = fields.Many2oneReference(
        string="Resource ID",
        model_field="res_model",
        required=True,
    )

    field_id = fields.Many2one(
        string="Field",
        comodel_name="ir.model.fields",
        ondelete="cascade",
        required=True,
        domain="[('model_id', '=', res_model_id)]",
    )

    conversion_script = fields.Text(
        string="Conversion Script",
        help=DEFAULT_CONVERSION_HEADER_HELP,
        required=True,
    )

    default_conversion_script = fields.Text(
        string="Default Conversion Script",
        compute="_compute_default_conversion_script",
        help="Conversion used when Conversion Script is empty, for the field type.",
    )

    @api.depends("field_id.ttype")
    def _compute_default_conversion_script(self):
        for record in self:
            record.default_conversion_script = _default_script(record.field_id.ttype) or (
                "raise ConversionError('Conversion script not available for field type \"%s\".')"
                % record.field_id.ttype
            )

    @api.constrains("res_model_id", "res_id", "field_id")
    def _check_field(self):
        for record in self.filtered_domain([("res_id", "!=", False), ("field_id", "!=", False)]):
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
                        "Field '%s' is not a valid field type for OS Environment Use. "
                        "Supported types are: %s.",
                        record.field_id.name,
                        ", ".join(SUPPORTED_TTYPES),
                    )
                )

    @api.onchange("res_model_id")
    def _onchange_res_model_id(self):
        for record in self:
            record.field_id = False

    @api.onchange("field_id")
    def _onchange_field_id(self):
        defaults = {_default_script(ttype) for ttype in DEFAULT_CONVERSION}
        for record in self:
            if not record.conversion_script or record.conversion_script in defaults:
                record.conversion_script = _default_script(record.field_id.ttype)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("field_id") and not vals.get("conversion_script"):
                ttype = self.env["ir.model.fields"].browse(vals["field_id"]).ttype
                vals["conversion_script"] = _default_script(ttype)
        records = super().create(vals_list)
        records.apply()
        return records

    def write(self, vals):
        res = super().write(vals)
        self.apply()
        return res

    def apply(self):
        for record in self.filtered_domain(
            [("os_env_id", "!=", False), ("res_id", "!=", False), ("field_id", "!=", False)]
        ):
            raw = os.getenv(record.os_env_id.key, default="")
            try:
                namespace = {
                    "value": raw,
                    "result": None,
                    "env": self.env,
                    "model": self.env[record.res_model],
                    "record": self.env[record.res_model].browse(record.res_id),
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
                value = namespace["result"]

            except (ValueError, TypeError) as e:
                # Don't leak a secret value from raw value nor from exception text.
                secret = record.os_env_id.is_value_secret
                raise ValidationError(
                    _(
                        'Invalid value "%(value)s" for field "%(field)s" (type %(type)s): %(error)s',  # noqa E501
                        value="********" if secret else raw,
                        field=record.field_id.name,
                        type=record.field_id.ttype,
                        error=type(e).__name__ if secret else e,
                    )
                ) from e
            target = self.env[record.res_model].browse(record.res_id).exists()
            if not target:
                _logger.warning(
                    'OS Environment Use %s: %s(%s) does not exist, skipping field "%s".',
                    record.id,
                    record.res_model,
                    record.res_id,
                    record.field_id.name,
                )
                continue
            target[record.field_id.name] = value

    def action_apply(self):
        try:
            with self.env.cr.savepoint():
                self.apply()
        except Exception as e:
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": _("Error"),
                    "message": e.args[0],
                    "type": "danger",
                    "sticky": True,
                },
            }
        else:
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
