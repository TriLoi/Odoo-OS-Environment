import logging
import os

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)


def get_initial_environ():
    """Return the environment the server process was started with.

    Odoo overwrites os.environ["TZ"] with "UTC" when it is imported
    (odoo/_monkeypatches), so os.environ no longer holds the container value.
    On Linux, /proc/self/environ keeps the initial environment.
    """
    try:
        with open("/proc/self/environ", "rb") as f:
            entries = f.read().split(b"\0")
    except OSError:
        _logger.warning(
            "/proc/self/environ is not readable: falling back to os.environ, "
            "where TZ may already be overwritten by Odoo."
        )
        return dict(os.environ)
    environ = {}
    for entry in entries:
        name, sep, value = entry.partition(b"=")
        if sep:
            environ[name.decode(errors="replace")] = value.decode(errors="replace")
    return environ


class variable(models.Model):
    _name = "os_env.variable"
    _description = "OS Environment Variable"
    _table = "os_env_variable"
    _order = "key"

    _unique_key = models.Constraint("UNIQUE(key)", "Key must be unique!")

    @api.depends("key")
    def _compute_display_name(self):
        for record in self:
            record.display_name = record.key

    def _register_hook(self):
        super()._register_hook()
        # Runs at each server start: only when the General Settings option is enabled.
        if self.env["ir.config_parameter"].sudo().get_bool("os_env.auto_discover"):
            self._discover_environment_variables()

    active = fields.Boolean(
        string="Active",
        default=True,
    )

    key = fields.Char(
        string="Key",
        required=True,
    )

    is_value_secret = fields.Boolean(
        string="Is Value Secret",
        default=True,
    )

    displayed_value = fields.Char(
        string="Value",
        compute="_compute_displayed_value",
    )

    @api.depends("key", "is_value_secret")
    def _compute_displayed_value(self):
        for record in self:
            # `key` is empty on a new record not yet filled in: the lookup needs a string.
            record.displayed_value = get_initial_environ().get(record.key or "", "")
            if record.is_value_secret and record.displayed_value:
                record.displayed_value = "********"

    is_from_code = fields.Boolean(
        string="From Code", compute="_compute_is_from_code", search="_search_is_from_code"
    )

    def _compute_is_from_code(self):
        for record in self:
            record.is_from_code = (
                self.env["ir.model.data"].search_count(
                    [
                        ("model", "=", self._name),
                        ("res_id", "=", record.id),
                        ("module", "!=", "__export__"),
                    ],
                    limit=1,
                )
                > 0
            )

    @api.model
    def _search_is_from_code(self, operator, value):
        # Records created from XML data (external ids) are "from code".
        if operator in ("=", "!="):
            values = {bool(value)}
        elif operator in ("in", "not in"):
            values = {bool(v) for v in value}
        else:
            raise NotImplementedError(_("Unsupported operator %s on From Code.", operator))
        code_ids = set(
            self.env["ir.model.data"].sudo().search([("model", "=", self._name)]).mapped("res_id")
        )
        # Evaluate the operator on each record's truth value, then return matching ids.
        matching = [
            record.id
            for record in self.search([])
            if ((record.id in code_ids) in values) == (operator in ("=", "in"))
        ]
        return [("id", "in", matching)]

    variable_mapping_ids = fields.One2many(
        comodel_name="os_env.variable_mapping",
        inverse_name="variable_id",
        string="Mappings",
    )

    variable_mapping_count = fields.Char(
        string="Mappings Count",
        compute="_compute_variable_mapping_count",
    )

    @api.depends("variable_mapping_ids")
    def _compute_variable_mapping_count(self):
        for record in self:
            record.variable_mapping_count = "0"

            uses_count = self.env["os_env.variable_mapping"].search_count(
                [("variable_id", "=", record.id), ("active", "in", [True, False])]
            )
            if uses_count != 0:
                record.variable_mapping_count = "%d / %d" % (
                    len(record.variable_mapping_ids),
                    uses_count,
                )

    @api.model_create_multi
    def create(self, vals_list):
        # Upsert instead insert
        # to override existing OS Environment Variables
        # created by _discover_environment_variables
        record_ids = []
        for vals in vals_list:
            existing = (
                self.search([("key", "=", vals.get("key"))], limit=1) if vals.get("key") else False
            )
            if existing:
                existing.write(vals)
                record_ids.append(existing.id)
            else:
                record_ids.append(super().create(vals).id)
        return self.browse(record_ids)

    def write(self, vals):
        res = super().write(vals)
        self.mapped("variable_mapping_ids").apply()
        return res

    @api.model
    def _discover_environment_variables(self):
        """Create an os_env record for each server environment variable that has none yet."""
        existing = set(self.search([("active", "in", [True, False])]).mapped("key"))
        self.create([{"key": key} for key in sorted(get_initial_environ()) if key not in existing])

    def action_apply(self):
        archived_records = self.filtered_domain([("active", "=", False)])
        if archived_records:
            raise ValidationError(
                _(
                    'Cannot apply archived OS environment variable(s) "%s".',
                    '", "'.join(archived_records.mapped("display_name")),
                )
            )
        no_mapping_records = self.filtered_domain([("variable_mapping_ids", "=", False)])
        if no_mapping_records:
            raise ValidationError(
                _(
                    'No mapping defined for OS environment variable(s) "%s".',
                    '", "'.join(no_mapping_records.mapped("display_name")),
                )
            )

        mappings = self.mapped("variable_mapping_ids")
        mappings.apply()

        # Check mapping apply error
        for mapping in mappings:
            if mapping.last_apply_error_date:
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
