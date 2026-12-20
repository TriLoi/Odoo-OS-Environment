import os

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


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
        return dict(os.environ)
    environ = {}
    for entry in entries:
        name, sep, value = entry.partition(b"=")
        if sep:
            environ[name.decode(errors="replace")] = value.decode(errors="replace")
    return environ


class os_env(models.Model):
    _name = "os_env.os_env"
    _description = "OS Environment Variable"
    _table = "os_env"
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

    os_env_use_ids = fields.One2many(
        comodel_name="os_env.os_env_use",
        inverse_name="os_env_id",
        string="Uses",
    )

    os_env_use_count = fields.Integer(
        string="Uses Count",
        compute="_compute_os_env_use_count",
    )

    @api.depends("os_env_use_ids")
    def _compute_os_env_use_count(self):
        for record in self:
            record.os_env_use_count = len(record.os_env_use_ids)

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

    @api.model
    def _discover_environment_variables(self):
        """Create an os_env record for each server environment variable that has none yet."""
        existing = set(self.search([]).mapped("key"))
        self.create([{"key": key} for key in sorted(get_initial_environ()) if key not in existing])

    def action_apply(self):
        no_use_records = self.filtered_domain([("os_env_use_ids", "=", False)])
        if no_use_records:
            raise ValidationError(
                _(
                    'No use defined for OS environment variable(s) "%s".',
                    '", "'.join(no_use_records.mapped("key")),
                )
            )

        for record in self:
            record.os_env_use_ids.apply()

        # Check use apply error
        for record in self:
            if record.last_apply_error_date:
                return {
                    "type": "ir.actions.client",
                    "tag": "display_notification",
                    "params": {
                        "title": _("Error"),
                        "message": _("Some use application(s) failed"),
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
