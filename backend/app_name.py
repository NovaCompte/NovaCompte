"""The name shown to the user. The technical identifiers keep the name the project started with.

Unchanged on purpose, so that existing installations, databases, exports and connected assistants
keep working: the newmoney.* files, the NEWMONEY_* variables, the "newmoney-export" format, the MCP
server key "newmoney", the "new-money" answer of /health, the single-instance mutex, the installer's
AppId and the settings folder (app_settings.SETTINGS_FOLDER_NAME).
"""

APP_NAME = "NovaCompte"
FORMER_NAME = "New Money"
"""Name shown until version 3.0.0: still the name of folders and shortcuts created back then."""
