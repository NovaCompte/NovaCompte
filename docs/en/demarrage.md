# Get started with NovaCompte

This document explains how to install NovaCompte, start it, protect your data and back it up. The [user guide](guide-utilisateur.md) then describes each tab.

## Your data

Your accounts are in a folder of your choice, on your machine, in a database encrypted with your password. There is no sign-up, no advertising and no usage tracking: the author of the software receives nothing.

NovaCompte connects to the internet only for the following features, and only if you use them:

| Feature | What is sent | To |
| --- | --- | --- |
| Markets tab, investment prices | The symbols or ISIN codes of your securities, the text you search for. Never your quantities or your amounts. | Yahoo Finance |
| Bank connection | Your read requests, with your own Enable Banking account | Enable Banking, then your bank |
| Check for updates, when you click, or once a day if you agreed to be told | Nothing but the request | GitHub |

An online AI assistant sends what it reads in your accounts to its publisher: the choice is yours.

**You are the only keeper of your data.** Nobody can find your password or your recovery key, and nobody but you has a copy of your accounts. Make backups on another disk.

## Install on Windows

There are two ways, your choice, and neither needs Python to be installed:

- **The installer** `NovaCompte-Setup-<version>.exe`: double-click it, no administrator rights needed. It installs NovaCompte in `%LOCALAPPDATA%\Programs\NovaCompte`, adds a shortcut in the Start menu and, if you leave the box ticked, on the desktop, then offers to start NovaCompte.
- **The zip** `NovaCompte-<version>.zip`: unzip it wherever you like, then double-click `NovaCompte.bat` (a black window appears for a moment).

The software is not signed: the first time you open the installer, Windows (SmartScreen) may show "Windows protected your PC". Click "More info", then "Run anyway".

On first start, NovaCompte asks you where to keep your data (`Documents\NovaCompte` is suggested), then an assistant has you create your password and gives you a recovery key (and, if you tick "I come from Microsoft Money", takes over your Money file at the end). NovaCompte opens in its own window, with an icon near the clock; **closing the window stops NovaCompte**. To take over your Microsoft Money history, see "Take over your Microsoft Money history" in the [user guide](guide-utilisateur.md#bring-over-your-microsoft-money-history).

Uninstalling (Windows Settings, Apps) removes the program, never your data or the settings file `%APPDATA%\New Money\settings.json`. To update: run the new installer over the old one. Details and troubleshooting are in the [user guide](guide-utilisateur.md#install-and-start-novacompte).

## Install on a Mac (beta)

You need a Mac with an Apple chip (M1 or later) and macOS 14 or later.

1. Open `NovaCompte-<version>-mac.dmg` and drag NovaCompte into Applications.
2. Open it from Applications. macOS refuses the first time, because the software is not signed.
3. Go to System Settings > Privacy & Security, then click "Open Anyway".

The folder suggested for your data is `NovaCompte` in your home folder. The red button hides the window; Cmd+Q stops NovaCompte. Details are in the [user guide](guide-utilisateur.md#on-a-mac-beta).

## Install on a server (Docker)

The same code is delivered as a Docker image, published with each version under the name `ghcr.io/novacompte/novacompte`, for Intel, AMD and 64-bit ARM processors. The file `packaging/docker/compose.yaml` is enough: `docker compose up -d` downloads and starts NovaCompte. The steps are in [docs/installation-web.md](installation-web.md).

For a service behind an HTTPS reverse proxy, see the section "Install NovaCompte on a server" of the [user guide](guide-utilisateur.md) and the chapter "Server mode" of the [developer documentation](../developpeur.md).

If you prefer to build the program yourself, `python packaging/build_web.py` prepares the package `NovaCompte-Web-<version>.zip`, with the same steps under the name `INSTALLATION.md`.

## Run from the source code

To develop or try the code without an installer.

### Prerequisites

- Windows.
- Python 3 installed and available in the terminal (`python` command).

On first start, the script creates a Python environment in the `.venv` folder and installs the dependencies listed in `requirements.txt`, at the exact versions of `constraints.txt`. An internet connection is needed for this installation. Everything else, including the fonts and icons of the interface, works offline, except the prices of the Markets tab.

### Start, stop, restart

| Action | Double-click | PowerShell |
| --- | --- | --- |
| Start | `start.bat` | `.\start.ps1` |
| Stop | `stop.bat` | `.\stop.ps1` |
| Restart | `restart.bat` | `.\restart.ps1` |

Starting opens the browser at http://127.0.0.1:8000. Leave the server window open as long as you use the application. The PowerShell scripts accept another port: `.\start.ps1 -Port 8001`.

#### Access the application from another device

By default, the server accepts only connections from the PC itself (`127.0.0.1`). To open it to another device on the local network (laptop, phone):

- `start.bat 0.0.0.0` (or `restart.bat 0.0.0.0`);
- or `.\start.ps1 -ListenHost 0.0.0.0` (or `.\restart.ps1 -ListenHost 0.0.0.0`).

Then open `http://<PC IP address>:8000` on the other device. The PowerShell script shows the possible addresses. If the page does not answer, the Windows firewall is blocking the port: allow inbound port 8000 for the "Private" network profile (administrator PowerShell: `New-NetFirewallRule -DisplayName "NovaCompte" -Direction Inbound -Protocol TCP -LocalPort 8000 -Action Allow -Profile Private`).

Warning: the password protects the data, but the traffic is not encrypted (HTTP). Each device must enter the password to access the data. Keep this for a trusted home network. The first start (creating the password) is done on the PC itself, not from another device. Use the IP address of the PC or its Windows name: another address is refused ("Address not allowed"). The MCP access point (`/mcp`) stays reserved for `127.0.0.1` and `localhost`, and requires a token.

Stopping only shuts down the NovaCompte server. If another program uses the port, the script reports it and does not stop it.

Only one NovaCompte runs at a time: `start.bat` refuses to start when NovaCompte is already running (installed or not), and also when port 8000 is busy, often because of a NovaCompte older than 2.1 left open: stop it with `stop.bat`, which recognises all versions (and the launcher), then start again. With `start.bat`, NovaCompte does not stop when you close the tab: only the server window counts. On first start, even from the repository, NovaCompte asks for the data folder; if there is a database in `data/` next to the code, leave the box "Move my current database" ticked. NovaCompte then stops and you must run `start.bat` again.

## Password and recovery key

Since version 2.0.0, the database is encrypted and a password is asked at each start. On first start, an assistant has you choose this password (at least 12 characters) and gives you a **recovery key**: print it or download it, and keep it away from the computer. Without it, a forgotten password means lost data. An existing unencrypted database is encrypted in place by the assistant. Details are in the [user guide](guide-utilisateur.md#security-and-password).

## Where the data is

The data folder is chosen on first start (`Documents\NovaCompte` by default) and can be changed later in Settings > Security > Data location. Its path is saved in `%APPDATA%\New Money\settings.json` (on a Mac: `NovaCompte` in your home folder, and `~/Library/Application Support/NovaCompte/settings.json`; to move this file: environment variable `NEWMONEY_SETTINGS`). It cannot be inside the program folder.

| In the data folder | Content |
| --- | --- |
| `data\newmoney.db` | The database (a single SQLite file, encrypted). |
| `data\newmoney.keys.json` | The key file: the key of the database, protected by your password. Back it up with the database. |
| `data\import_cache\` | The files being imported, between the analysis and the validation. |
| `backups\` | The automatic and manual backups (`newmoney_<date>_<heure>.db`), encrypted like the database. |
| `imports\` | An encrypted copy of each imported file (`.enc`), renamed with the date and time of the import. |
| `logs\` | The launcher log (`newmoney.log`), without any password. |

These folders are created at start if they do not exist, but only inside a data folder that exists: if the chosen folder cannot be found (external disk unplugged, network share switched off), NovaCompte says so and never creates another one in its place.

## Back up and restore

A backup of the database is made automatically:

- at each start;
- just before each import;
- just before each restore.

You can also back up by hand in the Settings tab, section "Backup and restore". To back up everything, just copy the whole data folder, with NovaCompte closed. Always keep the database and the key file together (`data` folder): the copy cannot be read without your password or your recovery key. Put this copy on another disk or on the network, but keep the database itself on a disk of this computer: a database placed on a network share can be damaged if the connection drops during a write.

To restore, choose a backup in the list of the Settings tab or send a `.db` file, then restart the application (installed: icon near the clock, "Quit", then start it again; from the source code: `restart.bat`).

## Use an AI assistant with NovaCompte

The application can give Claude (Claude Code, Claude Desktop), or another assistant that accepts MCP (LM Studio, Cursor, VS Code), access to your finances: questions about the month, searches for transactions, suggestions of categories that you then validate. This access is off by default. You turn it on in the Settings tab, where you also create the access token, then the configuration to copy (it contains the token). See the [user guide](guide-utilisateur.md#ai-assistants).

## Documentation

The documentation can also be read in the application, in the Help tab, with a search.

- [User guide](guide-utilisateur.md): use the software, tab by tab, with glossary and FAQ.
- [Architecture](../architecture.md): technical overview, data model, API, MCP server.
- [Developer documentation](../developpeur.md): detailed operation, conventions and recipes to evolve the code.

## Run the tests

From the folder, with the environment activated:

```bash
python -m pytest
```

The tests never use the real data folder or the real settings file. To build the installer, see the [developer documentation](../developpeur.md#distribution-windows).

## Licence

NovaCompte is free software, under the GNU AGPL licence version 3 (full text in the `LICENSE` file), provided **without any warranty**. The components of other authors and their licences are listed in the `licenses` folder of the installed software.
