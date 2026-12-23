{
    'name': "OS Environment",

    'summary': "Set record field values from OS environment variables.",

    'description': """
This module allows to define OS environment variables and their mappings in Odoo records.

    """,

    'author': "Tri-Loi CAO",
    'maintainer': "Tri-Loi CAO",
    'website': "https://github.com/TriLoi",
    'license': 'AGPL-3',

    'category': 'Technical',
    'version': '0.1',

    'depends': ['base', 'base_setup'],

    'data': [
        'security/roles_role_administrator.xml',

        'views/os_env.act.xml',
        'views/os_env.form.xml',
        'views/os_env.list.xml',
        'views/os_env.search.xml',
        'views/os_env_mapping.act.xml',
        'views/os_env_mapping.form.xml',
        'views/os_env_mapping.list.xml',
        'views/os_env_mapping.search.xml',
        'views/res_config_settings.xml',

        'wizards/os_env_mapping_reset_conversion_script.xml',

        'navigation/settings_technical_parameters_os_environment.xml',
        'navigation/settings_technical_parameters_os_environment_mappings.xml',
    ],

    'demo': [
        'demo/os_env_odoo_version.xml',
        'demo/os_env_lang.xml',
        'demo/os_env_tz.xml',
    ],

    'installable': True,
    'application': False,
    'auto_install': False,
}
