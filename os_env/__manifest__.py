{
    'name': "OS Environment",

    'summary': "Set record field values from OS environment variables.",

    'description': """
This module allows to define OS environment variables and their mappings in Odoo records.

    """,

    'author': "Tri-Loi CAO",
    'maintainer': "Tri-Loi CAO",
    'website': "https://github.com/TriLoi/Odoo-OS-Environment",
    'license': 'AGPL-3',

    'category': 'Technical',
    'version': '20.0.1.0.0',

    'depends': ['base', 'base_setup'],

    'data': [
        'security/roles_role_administrator.xml',

        'views/variable.act.xml',
        'views/variable.form.xml',
        'views/variable.list.xml',
        'views/variable.search.xml',
        'views/variable_mapping.act.xml',
        'views/variable_mapping.form.xml',
        'views/variable_mapping.list.xml',
        'views/variable_mapping.search.xml',
        'views/res_config_settings.xml',

        'wizards/variable_mapping_reset_conversion_script.xml',

        'navigation/settings_technical_parameters_os_environment.xml',
        'navigation/settings_technical_parameters_os_environment_mappings.xml',
    ],

    'demo': [
        'demo/variable_odoo_version.xml',
        'demo/variable_lang.xml',
        'demo/variable_tz.xml',
    ],

    'installable': True,
    'application': False,
    'auto_install': False,
}
