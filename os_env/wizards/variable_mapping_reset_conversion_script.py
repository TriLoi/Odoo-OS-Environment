from odoo import api, fields, models


class variable_mapping_reset_conversion_script(models.TransientModel):
    _name = "os_env.variable_mapping_reset_conversion_script"
    _description = "OS Environment Variable Mapping Reset Conversion Script Wizard"
    _table = "variable_mapping_reset_conversion_script"

    variable_mapping_id = fields.Many2one(
        comodel_name="os_env.variable_mapping",
        string="Mapping",
        required=True,
        ondelete="cascade",
    )

    variable_mapping_conversion_script = fields.Text(
        string="Conversion Script",
        related="variable_mapping_id.conversion_script",
        readonly=True,
    )

    new_conversion_script = fields.Text(
        string="Default Conversion Script",
        required=True,
    )

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        # The client only asks for the fields of the view, so read the context key directly.
        mapping_id = self.env.context.get("default_variable_mapping_id")
        if mapping_id:
            mapping = self.env["os_env.variable_mapping"].browse(mapping_id)
            res["new_conversion_script"] = mapping.default_conversion_script
        return res

    def action_save(self):
        self.ensure_one()
        self.variable_mapping_id.write({"conversion_script": self.new_conversion_script})
