import json
import logging
import os
import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)

# To search ref('module.xml_id') or ref("module.xml_id")
_REF_PATTERN = re.compile(r"""^ref\(\s*['"](.+?)['"]\s*\)$""")


def _nullable(convert):
    """Empty (or blank) environment value -> None, otherwise convert(env, field, stripped value)."""

    def wrapper(env, field, raw):
        value = raw.strip()
        return convert(env, field, value) if value else None

    return wrapper


def _simple(convert):
    """Adapt a converter of the value alone to the (env, field, value) signature."""
    return lambda env, field, value: convert(value)


def _record_id(env, field, value):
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


def _to_commands(env, field, value):
    """Comma-separated ids or XML ids, e.g. "1,ref('base.main_company')" -> [(6, 0, [1, 42])]."""
    return [(6, 0, [_record_id(env, field, v.strip()) for v in value.split(",") if v.strip()])]


# Field type -> function (env, field, raw string) -> value for that field.
# The keys are the allow-list: field types not listed here are refused by the constraint.
ENV_VALUE_CONVERTERS = {
    "char": lambda env, field, raw: raw,
    "text": lambda env, field, raw: raw,
    "html": lambda env, field, raw: raw,
    "selection": lambda env, field, raw: raw,
    "reference": lambda env, field, raw: raw,
    "boolean": _nullable(_simple(lambda v: v.lower() in ("1", "true", "yes", "on", "y"))),
    "integer": _nullable(_simple(int)),
    "many2one": _nullable(_record_id),
    "many2one_reference": _nullable(_simple(int)),
    "float": _nullable(_simple(float)),
    "monetary": _nullable(_simple(float)),
    "date": _nullable(_simple(fields.Date.to_date)),
    "datetime": _nullable(_simple(fields.Datetime.to_datetime)),
    "json": _nullable(_simple(json.loads)),
    "properties": _nullable(_simple(json.loads)),
    "many2many": _nullable(_to_commands),
    "one2many": _nullable(_to_commands),
}

SUPPORTED_TTYPES = tuple(ENV_VALUE_CONVERTERS)


class os_env_use(models.Model):
    _name = "os_env.os_env_use"
    _description = "OS Environment Variable Use"
    _table = "os_env_use"
    _order = "os_env_id, res_model_id, res_id, field_id"

    _unique_use = models.Constraint(
        "UNIQUE(os_env_id, res_model_id, res_id, field_id)", "Use must be unique!"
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

    @api.model_create_multi
    def create(self, vals_list):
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
            field = record.field_id
            raw = os.getenv(record.os_env_id.key, default="")
            try:
                value = ENV_VALUE_CONVERTERS[field.ttype](self.env, field, raw)
            except (ValueError, TypeError) as e:
                # Don't leak a secret value from raw value nor from exception text.
                secret = record.os_env_id.is_value_secret
                raise ValidationError(
                    _(
                        'Invalid value "%(value)s" for field "%(field)s" (type %(type)s): %(error)s',  # noqa E501
                        value="********" if secret else raw,
                        field=field.name,
                        type=field.ttype,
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
                    field.name,
                )
                continue
            target[field.name] = value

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
