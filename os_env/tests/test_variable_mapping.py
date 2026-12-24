from unittest.mock import patch

from odoo.tests import TransactionCase, tagged

ENVIRON_PATH = "odoo.addons.os_env.models.variable_mapping.get_initial_environ"


@tagged("post_install", "-at_install")
class TestVariableMapping(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "Initial name"})
        cls.model_partner = cls.env.ref("base.model_res_partner")
        cls.field_name = cls.env.ref("base.field_res_partner__name")

    def _mapping_vals(self, key, default_value=False, variable_active=True, active=True):
        variable = self.env["os_env.variable"].create({"key": key, "active": variable_active})
        return {
            "variable_id": variable.id,
            "res_model_id": self.model_partner.id,
            "res_id": self.partner.id,
            "field_id": self.field_name.id,
            "conversion_script": "result = value",
            "default_value": default_value,
            "active": active,
        }

    def test_value_is_applied_when_variable_is_defined(self):
        with patch(ENVIRON_PATH, return_value={"OS_ENV_TEST_SET": "From server"}):
            mapping = self.env["os_env.variable_mapping"].create(
                self._mapping_vals("OS_ENV_TEST_SET")
            )
        self.assertEqual(self.partner.name, "From server")
        self.assertTrue(mapping.last_apply_success_date)
        self.assertFalse(mapping.last_apply_error_date)

    def test_default_value_is_used_when_variable_is_missing(self):
        with patch(ENVIRON_PATH, return_value={}):
            mapping = self.env["os_env.variable_mapping"].create(
                self._mapping_vals("OS_ENV_TEST_DEFAULT", default_value="Fallback")
            )
        self.assertEqual(self.partner.name, "Fallback")
        self.assertTrue(mapping.last_apply_success_date)

    def test_missing_variable_without_default_is_an_error(self):
        with patch(ENVIRON_PATH, return_value={}):
            mapping = self.env["os_env.variable_mapping"].create(
                self._mapping_vals("OS_ENV_TEST_NO_DEFAULT")
            )
        self.assertEqual(self.partner.name, "Initial name")
        self.assertTrue(mapping.last_apply_error_date)
        self.assertIn("not defined on the server", mapping.last_apply_error_message)

    def test_archived_variable_is_not_applied(self):
        with patch(ENVIRON_PATH, return_value={"OS_ENV_TEST_ARCHIVED_VAR": "Should not apply"}):
            mapping = self.env["os_env.variable_mapping"].create(
                self._mapping_vals("OS_ENV_TEST_ARCHIVED_VAR", variable_active=False)
            )
        self.assertEqual(self.partner.name, "Initial name")
        self.assertFalse(mapping.last_apply_success_date)
        self.assertFalse(mapping.last_apply_error_date)

    def test_archived_mapping_is_not_applied(self):
        with patch(ENVIRON_PATH, return_value={"OS_ENV_TEST_ARCHIVED_MAP": "Should not apply"}):
            mapping = self.env["os_env.variable_mapping"].create(
                self._mapping_vals("OS_ENV_TEST_ARCHIVED_MAP", active=False)
            )
        self.assertEqual(self.partner.name, "Initial name")
        self.assertFalse(mapping.last_apply_success_date)
        self.assertFalse(mapping.last_apply_error_date)
