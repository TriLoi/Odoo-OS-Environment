from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    os_env_auto_discover = fields.Boolean(
        string="Auto-discover OS Environment Variables",
        config_parameter="os_env.auto_discover",
    )

    def set_values(self):
        super().set_values()
        if self.os_env_auto_discover:
            self.env["os_env.variable"].sudo()._discover_environment_variables()
