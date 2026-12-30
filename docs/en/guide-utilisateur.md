# User guide

This guide explains how to use NovaCompte, tab by tab. You need no computer knowledge. Words in bold are explained in the [glossary](#glossary).

To install and start the program, see [Install and start NovaCompte](#install-and-start-novacompte); the [getting started document](demarrage.md) gives the summary and how to start from the source code.

## Install and start NovaCompte

The following sections describe NovaCompte on Windows. On a Mac, read [On a Mac (beta)](#on-a-mac-beta): installation, the window and closing work differently there. The rest of the guide applies to both.

### Install

You get a choice of two files, with nothing else to install (no Python, no Java):

- **`NovaCompte-Setup-<version>.exe`**, the installer. Double-click it, choose your language (French comes first, choose English: see [Display and density](#display-and-density)), then follow the screens. It does not need administrator rights: NovaCompte is installed for you alone. The destination folder screen suggests `%LOCALAPPDATA%\Programs\NovaCompte`; the "Browse" button lets you choose another one (for example on drive D:), and `NovaCompte` is added to the name of the chosen folder. The folder must be empty or new, and accessible without administrator rights: a folder that already contains other files, or `C:\Program Files`, is refused with a message. This screen appears only on the first installation: an update is installed in the same folder as the previous one. It adds a "NovaCompte" shortcut to the Start menu and, if you leave the box ticked, to the desktop. At the end, the "Launch NovaCompte" box opens the program straight away.
- **`NovaCompte-<version>.zip`**, the version to unzip. Unzip the `NovaCompte` folder wherever you like, then double-click `NovaCompte.bat` inside it. A black window appears for a moment, then NovaCompte opens. Nothing is added to the Start menu: create a shortcut to `NovaCompte.bat` yourself if you want one.

To update, just run the new installer: it replaces the program and does not touch your data. Close NovaCompte first (menu of the icon next to the clock, "Quit"); the installer also tries to close it itself. With the zip: quit NovaCompte, delete the old `NovaCompte` folder and unzip the new one in its place; your data, kept in another folder, does not move.

### Windows warning (SmartScreen)

NovaCompte is not digitally signed: when you open the installer, Windows may show a blue screen "Windows protected your PC". It only means that the file is not signed and that Windows does not know it yet. Click **"More info"**, then **"Run anyway"**. Do this only for a file whose origin you know.

### First start and choice of folder

On the very first start, NovaCompte asks **where to keep your data**: the database, its backups and your imports. The suggested folder is `NovaCompte` in your Windows Documents folder (OneDrive included). To choose another one, click **"Browse..."** next to the field: the Windows "Browse For Folder" window opens (you can also create a new folder there), and the chosen folder appears in the field. You can also paste a full path. If you cannot see the window, it may be behind another one: NovaCompte tells you so if you click again.

- Prefer a disk of this computer. If you give a folder on a network share, NovaCompte warns you: "A database on a network share can be damaged if the connection drops during a write. Prefer a disk of this computer and put your backups on the network." You can still use it ("Use this folder anyway"), or choose another one.
- The folder is created if it does not exist. If it already holds a NovaCompte database (for example after a reinstallation or a change of computer), it is taken over as it is, and nothing is written over it.
- The folder cannot be inside the program folder: a reinstallation would erase it. NovaCompte refuses it.
- If a NovaCompte database was already next to the program (when you used it from the source code), the "Move my current database" box copies it into the new folder, checks every file, and only then deletes it from the old location. First stop the old version of NovaCompte if it is still running (`stop.bat` in its folder, or close its black window): as long as it holds the database open, the move is refused with "Close the old NovaCompte before you move your data." and nothing is touched.
- If the chosen folder already holds a database, yours is not moved: NovaCompte tells you so ("The chosen folder already holds a NovaCompte database: it is used as it is.") and your old database stays next to the program.
- After the move, NovaCompte reports the unencrypted files that arrived in the new folder with your data: Money extraction (`data\mny_extract`), bank statements left in plain text (`data\import_cache` and `imports`), old plaintext backups (`backups`). They contain your data in plain text. Nothing is deleted automatically: delete them yourself once you have checked your database.

At the top of this screen, "Français" and "English" change the language of NovaCompte. French is the language at the start, unless you chose English in the installer.

Once the folder is saved, NovaCompte restarts in a few seconds and shows the password assistant (see [Security and password](#security-and-password)). The choice is kept in `%APPDATA%\New Money\settings.json`, outside the program: updating or reinstalling NovaCompte does not change it.

The chosen folder goes into the list of your account folders, under a name taken from the folder on the disk (see [Several account folders](#several-account-folders)): you can add others and rename it.

If the chosen folder can no longer be found later (external disk unplugged, network share switched off), NovaCompte shows "The data folder cannot be found: <path>. Plug the disk in or choose another folder." and never creates an empty database in its place. Plug the disk back in, then click "Try again", or click "Choose another folder": this only erases the remembered folder, without touching the list of your account folders. The folder choice screen then offers, below the field, the folders of the list that are already known ("Or open one of your account folders:"), and the same block appears below "Try again" as long as the folder is missing.

### The window and the icon

NovaCompte opens in its own window (with no address bar and no tabs). It also places an icon next to the clock. A right-click on it offers "Open NovaCompte", "Lock" and "Quit"; a single click opens the window.

Windows 11 puts new icons in the hidden area: click the small **^** arrow to the left of the clock, and you find the NovaCompte icon there (its tooltip shows NovaCompte and the local address). To keep it visible, drag it from this area to the taskbar, next to the clock. The icon is not essential: the window is enough to work.

### Closing the window: quit or minimise

There is no black window to watch. **When you close the NovaCompte window (the cross), NovaCompte asks you, a few seconds later, whether you want to quit it**:

- **Yes**: NovaCompte stops.
- **No**: NovaCompte is minimised to the notification area, near the clock. It keeps running with no window; a click on its icon reopens the window. Automatic locking applies as usual: after the inactivity delay, the password is asked again.
- **Cancel** (or the cross of the question): the window reopens.

The question appears only when the last NovaCompte window is closed: closing one of two windows, or reloading the page, asks nothing. The NovaCompte window is a Microsoft Edge window, which cannot ask this question before it closes: that is why it comes just after. The usual "Minimise" button of the window (the dash, top right) puts it in the taskbar, with no question.

If the icon next to the clock could not be shown, there would be no way to get back to a minimised NovaCompte: in that case, closing the window stops NovaCompte about ten seconds later, with no question.

- NovaCompte never stops in the middle of an import or a conversion: it waits for the operation to end.
- It also stops if no window shows any sign of life for three minutes (for example after the computer has gone to sleep).
- When Claude is using NovaCompte (see [AI assistants](#ai-assistants)), the stop is put off by five minutes after its last question.
- "Quit" in the icon menu stops NovaCompte at once, whether it is minimised or not.

If you start NovaCompte while it is already running, it does not start a second copy: it opens a window on the one that is running. NovaCompte uses port 8000 of this computer, or the first free one up to 8010.

### Uninstall

Windows Settings > Apps > NovaCompte > Uninstall. The program is removed, **your data stays**: the folder chosen on the first start (database, backups, imports, logs) and the setting `%APPDATA%\New Money\settings.json` are not touched. If you reinstall NovaCompte later, it therefore finds your database again. To erase your data for good, delete this folder yourself. With the zip, there is nothing to uninstall: quit NovaCompte and delete the unzipped `NovaCompte` folder; your data stays in the same way.

### If NovaCompte does not start

A message states the problem (another program uses ports 8000 to 8010, incomplete installation, cannot start). The details are in the log `newmoney.log`, in the `logs` folder of your data folder (or in `%APPDATA%\New Money\logs` as long as no folder is chosen or reachable). It contains no password.

### On a Mac (beta)

NovaCompte also exists for Mac, in **beta**: the features are the same as on Windows, but this version is recent. Keep a backup on another disk (see [Backup and restore](#backup-and-restore)). You need a Mac with an Apple chip (M1 or later) and macOS 14 or later. A Mac with an Intel processor is not suitable.

#### Install on a Mac

1. Open the `NovaCompte-<version>-mac.dmg` file, then drag **NovaCompte** into the **Applications** folder.
2. Eject the "NovaCompte" disk image in the Finder.
3. Open NovaCompte from the Applications folder. macOS refuses the first time: NovaCompte is not signed with Apple. Close the message without moving the application to the Bin.
4. Open **System Settings > Privacy & Security**, scroll down to the message that names NovaCompte and click **"Open Anyway"**. macOS asks for confirmation, and sometimes for your login password.

Do this only for a file whose origin you know. The question comes back only after an update.

NovaCompte cannot be used from the disk image: if you open it there, it first asks to be dragged into Applications, then stops.

To update: quit NovaCompte (Cmd+Q), then drag the new version into Applications and agree to replace the old one. Your data is in another folder and does not move.

#### Where to keep your data on a Mac

The suggested folder is `NovaCompte` in your home folder (the one that carries your name, with the little house in the Finder). This is not Documents: many Macs send Documents and Desktop to iCloud, which can remove a file from the disk to save space. NovaCompte warns you if you choose Documents, Desktop, iCloud Drive, OneDrive, Dropbox or a network disk. You can still confirm.

An account folder can go from a PC to a Mac and back: quit NovaCompte, copy the whole folder, then point to it on the first start or in Settings, "Open an existing folder". The full export also works (see [Backup and restore](#backup-and-restore)).

#### Close or quit on a Mac

| Action | Effect |
| --- | --- |
| Red button or Cmd+W | The window hides. NovaCompte keeps running, and so does a connected AI assistant. |
| Click on the Dock icon | The window comes back as you left it. |
| Cmd+Q, or "Quit" in the Dock | NovaCompte stops and locks your data. |

So NovaCompte does not ask the "quit or minimise" question and never stops by itself. Locking after inactivity applies whether the window is hidden or not, and the time the Mac spends asleep counts. If an entry is not saved, Cmd+Q asks for confirmation first.

The menu bar also offers "Lock NovaCompte" (Cmd+L), "Reload" (Cmd+R) and the text size (Cmd+plus, Cmd+minus, Cmd+0).

Each download (backup, export, CSV file, recovery key) opens the Mac "Save" window. Links to another site, including your bank's, open in your usual browser.

#### Uninstall on a Mac

Quit NovaCompte, then move it to the Bin from the Applications folder. **Your data stays**: your account folder, and the setting `~/Library/Application Support/NovaCompte`. Delete them yourself if you want to erase everything.

#### What remains to be checked on a Mac

The Mac version is tested automatically on GitHub's Macs (macOS 15 and 26). A person on their own Mac has not yet confirmed:

- the first opening with "Open Anyway";
- macOS 14;
- installing the extension in Claude Desktop for Mac;
- printing the recovery key on a real printer;
- putting a laptop to sleep for a long time.

## Install NovaCompte on a server

This section is for anyone who wants NovaCompte running permanently on a server (for example a homelab with Docker), used from several devices: laptop, desktop computer, tablet. The Windows installer remains valid and does not change; server mode is another way of delivering the same program.

### What you need

NovaCompte downloads ready to use: a single file, `compose.yaml`, is all Docker needs to install it and update it. The [step-by-step procedure](https://github.com/novacompte/novacompte/blob/main/docs/installation-web.md) covers the simple installation at home, without a reverse proxy: NovaCompte then answers over HTTP on the local network. The rest of this section describes the installation behind an HTTPS reverse proxy.

- A machine that runs Docker (Intel, AMD or ARM 64-bit processor), and the file [compose.yaml](https://github.com/novacompte/novacompte/blob/main/packaging/docker/compose.yaml) with its `.env.example`.
- An HTTPS reverse proxy in front of NovaCompte (for example Nginx Proxy Manager), which passes on the `X-Forwarded-For` and `X-Forwarded-Proto` headers.
- In the `.env` file: `NEWMONEY_ALLOWED_HOSTS` (the site name, for example `money.exemple.fr`) and `NEWMONEY_TRUSTED_PROXIES` (the exact address of the reverse proxy, for example `192.168.1.10`, without `/24`). When the proxy address is filled in, only the proxy can talk to NovaCompte: all direct access is refused, including from the local network.
- Nothing to prepare for the data: it goes into the Docker volume `newmoney-data`. If you prefer a folder of the machine (`./data:/data` in `compose.yaml`), create it **before** the first start and give it to user 1000 of the container: `mkdir -p data && chown 1000:1000 data`. Otherwise Docker creates it in the name of root and NovaCompte cannot write to it.

To update: make a full export, then `docker compose pull` and `docker compose up -d`, or the equivalent button in Portainer or on your NAS. NovaCompte is then locked until you enter the password.

A container has only **one account folder**: the one in the volume. The list of folders, the "Account folders" card and the "Change folder" link do not exist in server mode, and Claude's tokens stay in the database. For two separate folders, run two containers, each with its own volume (see [Several account folders](#several-account-folders)).

### If the site does not answer

Read the server log with `docker compose logs newmoney`.

- NovaCompte stops at start-up, with a message in French, only in these cases: an unreadable value (for example `NEWMONEY_TRUSTED_PROXIES` with a typing error, or an address followed by `/24`), a loopback address (`127.0.0.1`) among the proxies, the `NEWMONEY_DATA_DIR` variable missing, or a data folder it cannot write to (the message gives the `chown` command).
- "Address not allowed" (error 400) on every page: the name typed in the browser is not in `NEWMONEY_ALLOWED_HOSTS`.
- "Direct access refused: use the address of the server" (error 403): the request does not come from the address declared in `NEWMONEY_TRUSTED_PROXIES`. Each access line of the log gives the address that called NovaCompte, just before the requested page (for example `192.168.1.10:51234 - "GET / HTTP/1.1" 403`): this is the proxy address as seen from the container, to copy into `NEWMONEY_TRUSTED_PROXIES`.
- `NEWMONEY_TRUSTED_PROXIES` empty: NovaCompte then accepts direct HTTP access, without a proxy. The log reports this at start-up with a warning; use it only for a trial.
- Data folder cannot be found (lock screen): the volume is not mounted where `NEWMONEY_DATA_DIR` says. Correct `compose.yaml`, then restart the container.

### First start: the installation token

On a server, any device on the network could try to create the password in place of the owner. NovaCompte therefore asks for an **installation token**, shown only once in the server log at the first start:

1. Start the container, then read the log: `docker compose logs newmoney`. The line "Jeton d'installation NovaCompte : ..." (NovaCompte installation token) gives the token.
2. Open the site address in a browser. The first-start assistant asks for the token before it creates the password (or restores a full export).
3. The token stops working as soon as the database exists. If you lose it before that, restart the container: a new token is drawn.

The rest of the assistant (password, recovery key) is the one described in [First start](#first-start). There is no choice of data folder: the server fixes it, and the screens and buttons related to it are hidden.

### Bring over your database from a PC (migration)

Only once, with no loss, with a full export:

1. Close NovaCompte on all PCs.
2. In the exe, make the **full export** (encrypted database, key file, recent imports).
3. At the first start of the server, enter the token, then choose "Restore a full export" with the password of the export.
4. Compare the balances of a few accounts with those of the exe.
5. **Rename the old data folder** (for example by adding "- archive 2026-12") so that the exe does not reopen it out of habit: two databases that each change on their own side never join up again. Do not delete it.

An unencrypted database (from before 2.0.0) cannot be converted on the server: the lock screen says so. Convert it in the exe first, then use the full export.

### Use the site from your devices

- Open the site address in the browser of each device and enter the password: each device opens its own session.
- In Edge, the Apps menu, "Install this site as an app" creates a shortcut that opens in its own window, like the exe.
- **Locking is shared by all devices.** After a restart of the container or of the machine, NovaCompte is locked until one of the devices enters the password. The "Lock" button and the inactivity delay apply to everyone: locking from the tablet also locks the laptop, and activity on one device puts off locking for all. A device left with no activity for the delay still asks for the password again, even if another one stays active.
- Backups are made as usual, in the data folder of the server (the volume), encrypted. Plan the backup of this volume.
- The restart that NovaCompte itself asks for is done by Docker (`restart: unless-stopped`); the page waits and comes back.

### Connect Claude to the server

In Settings > AI assistants (MCP), turn on the switch, then create the token of each client, as described in [AI assistants](#ai-assistants). Two differences on a server:

- **Claude Desktop**: "Download the extension" gives a `.mcpb` file whose address is that of the site (`https://.../mcp`). Install it in Claude Desktop from its download folder and paste the token. The button that opens the extension folder does not exist on a server.
- **Claude Code**: its card is in the collapsed "Advanced mode: Claude Code (terminal, VS Code)" block at the bottom of Settings > AI assistants (MCP). The "Connect Claude Code" button does not exist (the server does not have Claude Code). Create the `claude_code` token: the `claude mcp add` command to copy, with the site address and the token, is shown; run it in the terminal of the computer where Claude Code is.
- Claude's `import_analyze` tool does not read the files on your PC: import your statements with the Import tab.

## First steps

1. Start NovaCompte with its shortcut (see [Install and start NovaCompte](#install-and-start-novacompte)); from the source code, double-click `start.bat`. On the first start, NovaCompte asks for your data folder, then an assistant has you choose a password and gives you a recovery key to put away; after that, the password is asked at each start (see [Security and password](#security-and-password)).
   To use NovaCompte from another device at home (laptop, phone), run `start.bat 0.0.0.0`: the procedure and the precautions are in the [getting started document](demarrage.md). The first start (creating the password, or taking over an existing database) is done on the PC itself: from another device, the assistant answers "The password is created from the computer that runs NovaCompte". The other device opens NovaCompte with the IP address of the PC or with its name (`http://<nom du PC>:8000`); any other address is refused ("Address not allowed").
2. Go to the **Categories** tab and click "Import the default categories". You get a complete list of expense and income categories, which you can change.
3. Go to the **Accounts** tab:
   - add the people of the family ("Add a person");
   - add each bank account ("Add an account") with its owner, its opening balance and its opening date.
4. Go to the **Import** tab and import your statements or your Microsoft Money history. To take over all of Money in one go, do it before you add accounts by hand: see [Take over your Microsoft Money history](#bring-over-your-microsoft-money-history).
5. Check the transactions in the **Transactions** tab, then look at your figures in **Dashboard** and **Reports**.

### Find your way around the interface

The menu on the left gives access to the pages of the program, which this guide calls tabs: Dashboard, Transactions, Reports and Import for day-to-day follow-up, then Accounts, Categories and Rules for setting up. Settings and Help are at the bottom of the menu.

- The button at the top of the menu reduces it to a column of icons, to leave more room for tables. A second click restores it. On a narrow screen the menu is reduced automatically; on a phone it opens with the button at the top left.
- At the bottom of the menu, "Dark theme" (or "Light theme") changes the display. Your choice is remembered; with no choice, NovaCompte follows the setting of your computer.
- At the bottom of the menu, "Hide amounts" (the crossed-out eye) blurs all figures, on all tabs: see [Hide amounts](#hide-amounts).
- The address shown by the browser follows the open tab (for example `#transactions`): reloading the page or using the browser's back button does not take you back to the start.
- The buttons of a row (edit, delete...) are icons: leave the mouse over them to read their name.
- Every deletion asks for confirmation in a window. The Escape key or "Cancel" closes it without doing anything.
- Amounts are shown in the English way: `1,234.50`. Negative amounts are in red.
- When NovaCompte is working (reading prices on the internet, backup, import, working out a report...), a thin blue bar runs across the top of the page and the area being updated fades. For long operations, a small label at the bottom right says what is happening (for example "Reading the prices online...") and shows the time elapsed after 8 seconds. As long as it is there, the application is not frozen: wait until it disappears.

## Dashboard tab

The dashboard. It is made of **blocks** that you choose, arrange and size yourself. There are two kinds of blocks:

- the **built-in blocks**, present from the start:
  - "Net worth": the total net worth (the sum of the balances of the open accounts, excluding [accounts tracked separately](#account-tracked-separately)), with its change over the current month and since the start of the curve (an account closed since then keeps its past in the curve: taking the money out of it is not a gain);
  - "To do": transactions with no category (transfers are never among them, nor are accounts marked "Leave out of the uncategorised total"), probable transfers to confirm, transfers waiting for their counterpart, alerts from followed [subscriptions](#subscriptions-tab) and regular payments to review. "See these transactions" and "See these transfers" open Transactions on "All accounts", filtered on exactly the rows counted; for probable transfers, "See these transfers" opens the [Probable transfers](#confirm-the-probable-transfers) list. This block is shown only if it has something to report;
  - "Change in the balance": the total balance over the last 12 months;
  - "Top categories of the month": the 5 categories where you have spent the most this month (income, such as salary, is not in it; transfers between accounts excluded), with a bar in proportion to the largest one;
  - "By account" and "By person": the balances (clicking an account opens its transactions). "By account" also shows the type of each account and sorts with a click on a header: "Account" (name), "Type" or "Balance". A second click reverses the order; the chosen sort is remembered from one opening to the next;
- the **blocks fed by a report**: a favourite from the Reports tab, shown as a table or as a chart.

The balances on the dashboard are today's: a transaction dated in the future does not yet count in the net worth, "By account" or "By person". The Accounts page shows the balance with all the transactions entered.

Amounts in different currencies are never added together, because NovaCompte keeps no exchange rate. "Total net worth", its curve and "Top categories of the month" cover the accounts in euros; each other currency has its own figure ("Accounts in USD"). If none of your accounts is in euros, these figures are in the currency of most of your accounts.

The figures are worked out again each time you open the tab: after an import or an entry, just come back to the dashboard to see them up to date. A block keeps the setting of its report, not its figures: a report on "Current year" or "Last 12 months" moves forward by itself with the calendar. Each block loads separately; if one fails, it shows "Try again" and the others remain readable.

The title of a block fed by a report opens that report in the Reports tab, where you can change it and see the detail of the amounts: the small arrow next to the title reminds you of this.

A block shown as a table keeps a limited height: when the table is longer, a scroll bar appears on the right of the block, and a double-arrow button "Show the whole table" appears in its header. One click unrolls the whole table, with no scroll bar: you scroll the page to read it. The same button, "Collapse the table", brings it back to its limited height. The choice is remembered for each block, from one opening to the next, on this computer or this browser.

### Hide amounts

The eye-shaped button, at the top right of the dashboard (and "Hide amounts" at the bottom of the menu), blurs all amounts: someone is looking at your screen, you are sharing your screen, you are in a public place. The amounts stay in place, blurred and unreadable; the rest (account names, categories, dates) stays readable.

- The mode applies to all tabs: balances and totals of accounts, tiles and tables of the dashboard, Debit, Credit and Balance columns of the transactions, cells and charts of the reports.
- Charts are blurred entirely, since their figures are drawn inside the picture.
- The open eye ("Show amounts") makes them readable again.
- The choice is remembered: if you close NovaCompte in hidden mode, it reopens in hidden mode, without showing the figures at start-up.
- To have the amounts hidden at each unlocking, even if you had shown them the time before, choose "Always hidden (discreet mode)" in Settings > Display, "Amounts after unlocking" list: see [Display and density](#display-and-density).
- To enter an amount, click in its box: it becomes readable again as long as you are typing in it.
- Confirmation windows (deletion, change of amount, split) always show the amounts: they open only after an action on your part.

### Customise the dashboard

Click "Customise", at the top right. Each block then shows its position number and its settings. Each change is saved at once; "Finish" leaves this mode.

- **Move**: the "Move before" and "Move after" arrows swap the block with its neighbour. The blocks read like a text, from left to right and then on the next line: the position number (1, 2, 3...) sets the order, and the place on screen follows from it. A block goes to the next line when it no longer fits in the row.
- **Width**: "1/3", "1/2" or "Full width". To make a block start a new row, widen the previous one or set it to full width. On a narrow screen, the blocks take the whole width.
- **Display** (blocks fed by a report): see [The displays of a report](#the-displays-of-a-report).
- **Balance of the period** (Bars, Line, Areas and Doughnut charts): when ticked, the box adds below the dates of the block a line "Balance of the period +X €", the balance of the whole period of the report (income minus expenses). Handy for a month-by-month chart, which shows no total. The setting is saved with the block.
- **Remove**: the bin. For a block fed by a report, NovaCompte asks whether it should also delete the report; "Keep the report" leaves it in the Reports tab. A removed built-in block is put back with "Add a block".

"Add a block" offers three sources:

- "A saved report": one of your favourites;
- "A new report": give it a name, a period, a direction, rows and columns. The report is created at the same time as the block; its other settings (filters, comparison) are then made in the Reports tab;
- "A built-in block": those that are not already shown.

### The displays of a report

| Display | What it shows | Condition |
| --- | --- | --- |
| Table | The full pivot table, with its totals and its balance. | None. |
| Bars | Bars stacked by period, or horizontal bars for the largest rows. | None. |
| Line | One line per row, over time. | Columns by month, quarter or year. |
| Areas | Like the line chart, as stacked areas: the thickness shows the weight of each row. | Columns by month, quarter or year. |
| Doughnut | The share of each row in the total of the period. | None. |
| Key figure | A total in large figures (expenses, income or balance), and the difference if the report compares with another period. | None. |
| Sankey | The money flows, see [Sankey diagram](#sankey-diagram). | "Categories (tree)" rows. |

A chart draws one part of the report at a time: expenses by default, or income (setting of the block in Customise mode, or list next to the display in the Reports tab). Bars have a third choice, "Expenses and income": for each period, income goes up in green above zero, expenses go down in red below, and a black line follows the balance (income minus expenses); without period columns, there is a single "Total" column. The line chart has the same choice: a green line for income, a red one for expenses (both positive, so the gap between them reads directly) and the balance as a dotted line, filled in green when it is above zero and in red below; the zero line is marked. The periods where you spent more than you earned show at a glance. Beyond 8 rows, the smallest are grouped into "Other". An unfavourable difference (more expenses, less income) is in red.

If you change a report so that the display of its block no longer suits it (for example a line chart for a report that no longer has columns by month), the block shows the table and tells you. Then choose another display.

### Sankey diagram

A drawing where the thickness of each band follows the amount. There are three shapes, to choose in the block:

- "Expenses": the total of expenses, then the categories, then the subcategories;
- "Income": the subcategories, then the categories, then the total of income;
- "Full flow": on the left the income categories, in the centre the "Total", then the expense categories, the savings and what is left, and finally the expense subcategories. This shape needs a report whose "Direction" covers expenses and income.

"Depth" chooses between the categories alone and the categories with their subcategories. In the full flow, income stops at the category so that the drawing stays readable; the "Income" shape gives the detail.

The Sankey uses the filters of the report (period, accounts, people, excluded categories, "Small amounts"). Transfers are never counted in the categories. A band too thin to carry a readable label (a few pixels) stays without a label, so that names do not overlap: hover over the band to read its name and amount, or increase "Small amounts" to group these small amounts.

**Savings**, in the full flow, are what you really put aside: the net of the transfers between your everyday accounts and your savings accounts. A savings account is an account whose [availability](#availability) is "Available savings", "Locked savings" or "Investments" (Accounts tab). Depending on the case:

- you saved: a "Savings" band leaves the Total; "Left on the accounts" is what was neither spent nor transferred;
- you took money back from savings: "Taken back from savings" arrives on the left;
- you spent more than what came in: "Taken from the accounts" arrives on the left;
- no account has a savings availability, or the report filters by category, text or amount: the drawing shows only the "Balance" (income minus expenses), and the block says so.

Below the drawing, the block reports what it could not represent: a category whose net has the opposite sign (refunds larger than expenses, for example) cannot be drawn; it is listed with its amount. It also lists the accounts without an availability, to fill in for a reliable savings calculation.

Backups, formerly at the bottom of this tab, are in the Settings tab (see [Backup and restore](#backup-and-restore)).

## Accounts tab

Accounts are grouped by owner, with the total of each group. Each row shows the name, the type, the **availability**, the institution, the number of transactions to sort and the current balance. A group that mixes several currencies shows one total per currency: they are never added together.

- Clicking the name of an account opens its transactions in the Transactions tab.
- The "N to sort" pill counts the transactions of the account with no category (transfers and split transactions excluded). Clicking it opens the account in the Transactions tab, filtered on "(uncategorised)". There is no pill when everything is sorted. It is grey for an account left out of the total (see [Leave an account out of the uncategorised total](#leave-an-account-out-of-the-uncategorised-total)).
- The **Last transaction** column gives the age of the account's data: "today", "yesterday", "12 d ago", "3 months ago". It counts from the date of the last transaction, not from the import: a statement imported today but ending ten days ago leaves an account ten days old. Transactions dated in the future do not count. For an account fed by imports, the pill is green up to 7 days, orange up to 30 and red beyond that; it stays grey for an account that was never imported (kept by hand or taken over from Money) and for a closed account. Hover over it to read the exact date of the last transaction and of the last import. See also [Account freshness](#freshness-of-the-accounts) in the Import tab.
- The counters are updated when you come back to the Accounts tab.
- The pencil ("Edit") opens the form filled in with the account, at the top of the page. Change what you need, then click "Save", or "Cancel".
- Closed accounts are hidden. Tick "Show closed accounts" to see them, greyed out with the mention "(closed)".
- The "Filter accounts" field, at the top right, keeps only the accounts whose name, institution or owner contains the text typed (accents and capitals are ignored).
- The "Sort" list orders the accounts of each owner by name (A-Z or Z-A), by type (A-Z or Z-A), by highest amount first or by lowest amount first. When two are equal, the alphabetical order of names applies. The totals per owner do not change.
- The headings **Account**, **Type** and **Balance** above the list sort in the same way: one click sorts by that column (the balance starts with the largest), a second click reverses the order, and a small arrow shows the current sort. The "Sort" list follows your click. Favourites stay at the top of their owner. On a narrow screen, these headings are hidden: use the "Sort" list.
- The chosen sort is remembered: the Accounts page uses it again the next time you open NovaCompte. It is saved in the database, so it is also kept by backups and the full export.
- The star at the end of a row makes the account a **favourite** (it fills in); another click removes it. Favourites go to the top of their owner, whatever the sort, and to the top of all account lists in NovaCompte (Transactions, Import, Rules, Reports), the other accounts following in alphabetical order.
- The bin ("Delete") deletes the account, after confirmation, only if it is no longer used: no transaction, no import in the history, no rule that targets it or is limited to it, no loan paid from it and no waiting transfer to it. Its link to a bank account (Banks tab) and its past reconciliations disappear with it. Otherwise NovaCompte refuses and says what holds it. For an account that is no longer in use but keeps its history, tick "Closed account" in its record instead.

### Add or edit a person

Click "Add a person" at the top right, enter a name, choose a colour, then "Add". The cross of the form closes it.

To edit a person, click the pencil next to their name, at the head of their accounts: the form opens with their name and colour, then "Save" (or "Cancel"). A person with no account also has their block, so that you can attach accounts to them.

The form lists the person's accounts (ticked) and the accounts with no owner (unticked), closed accounts included:

- tick an account with no owner to attach it to the person;
- untick one of their accounts to put it back to "No owner".

Another person's accounts are not in the list: to change their owner, edit the account itself. These boxes also work when adding: a new person can receive accounts as soon as they are created.

### Add an account

Click "Add an account" at the top right and fill in:

| Field | What it is for |
| --- | --- |
| Account name | The name shown everywhere. For a Money import, it must be identical to the name of the account in Money (see [transfers](#transfer-between-accounts)). |
| Owner | The person the account belongs to, or "(no owner)". |
| Type | The exact product: Current, Card, Cash, Savings account / available savings, Locked savings (PEL, CEL, term deposit), Life insurance, PEA (French share savings plan), PER (pension), PEE / company savings plan or Securities account. Choosing a type fills in the matching availability (see the table below). The Loan type is not chosen here: a Loan account is created with its record in the [Loans tab](#loans-tab). On a Loan account, the type and availability are shown but locked. |
| Availability | Deduced from the type, it is used to work out the available savings (see [glossary](#availability)). You can change it for a special case, for example a PER that you consider an investment: choose the type first, then the availability. A Loan account has the availability "Debts", given when it is created. |
| Institution | The bank, for the record. |
| Opening balance | The balance of the account on its opening date. |
| Opening date | From when the account counts in the net worth. |
| Closed account | Tick when the account is closed (see [Closed account](#closed-account)). |
| Track the securities of this account | Tick for a PEA, PEE, PER, a life insurance or a securities account (see [Investments tab](#investments-tab)). |
| Leave out of the uncategorised total | Tick for an account whose transactions you do not sort (see below). |

Availability given by each type:

| Type | Availability |
| --- | --- |
| Current, Card, Cash | Current account |
| Savings account / available savings | Available savings |
| Locked savings (PEL, CEL, term deposit), PER (pension), PEE / company savings plan | Locked savings |
| Life insurance, PEA, Securities account | Investments |

Accounts created before this version received their exact type from their name: a "Securities" account named "... Assurance Vie" became Life insurance, a "Savings" account named "PEL ..." became Locked savings. Their availability did not change. Check the list once and correct any type that was guessed wrong.

Click "Add".

### Leave an account out of the uncategorised total

Some accounts are not worth sorting, for example a joint account kept by someone else. Edit the account, tick "Leave out of the uncategorised total", then "Save".

- Its transactions with no category no longer count in the dashboard alert, nor in the checks and the monthly review that Claude reads.
- Its row keeps its "N to sort" pill, in grey, and the mention "Not in the uncategorised total": you can still open and sort them.
- The amounts of the account still count in balances, net worth and reports.
- In "All accounts" with the "(uncategorised)" filter, its transactions also appear.

Untick the box to make it count again.

### Account tracked separately

Some accounts are followed in NovaCompte without being your money: the household joint account, a child's account. What you pay into it is an **expense** for you (for example the category "Compte Commun Virement"), and on the other side a top-up or income for that account. It is not a transfer between two of your accounts.

Edit the account, tick "Account tracked separately", then "Save". Its row shows the mention "Tracked separately". Then:

- It no longer counts in the dashboard: net worth, split by person and by account, change in the balance, top categories of the month. A person who only has accounts tracked separately no longer appears there.
- It never enters the probable transfers: your payments to it remain expenses; they do not come out as "transfer to confirm".
- It does not count in the Net worth view of the reports, unless you choose "With" or "Only" in "Accounts tracked separately", or tick the account itself or its person.
- It does not count in the available savings or in the monthly review that Claude reads; a transfer to it is not savings, either for that review or in the Sankey.

What does not change:

- **The pivot table**: each report keeps its account filter. Untick this account in your personal reports, and create reports dedicated to this account to follow what it consumes (electricity, loan, household shopping).
- Its transactions with no category stay in "to sort", so that you can categorise them.
- You can still declare a transfer to this account yourself (category list, "transfer" rule or Money file).

To sort the top-ups automatically, create rules limited to this account, for example "Description contains MARGOT" to "Virement Margot". Untick the box to make it an account like the others again: nothing is changed in its transactions.

### Deferred debit card

With a deferred debit card, the bank takes all the purchases of the month in one go. In NovaCompte, this card has its own account:

- each purchase is an expense of the Card account, on its date and in its category;
- the debit of the month is a transfer from the current account to the card, not an expense: nothing is counted twice.

To set it up:

1. Add an account of the "Card" type (see [Add an account](#add-an-account)). In "Opening balance", enter the amount already spent with the card and not yet debited on the opening date, as a negative number: for example -180.00. Without it, the first debit would leave a balance that is too high.
2. In the [Rules tab](#rules-tab), create a rule that recognises the description of the debit, for example "Description contains CARTE DIFFEREE", and choose "Transfer: <your card>". Copy the words as your bank writes them, accents included (for example "Relevé différé Carte" at Boursorama). Pick words that the purchases of the current account do not have. Limit the rule to the current account.
3. Import the card statement into the Card account, and that of the current account into the current account.

After that, there is nothing left to do each month. When the debit arrives, NovaCompte looks for the settlement in the Card account (same amount, at most 15 days apart) and links the two. If it is not there, it creates it: the debt of the card goes down at once. If the card statement contains this settlement later, its line takes the place of the created transaction (status "Transfer already entered"), with no duplicate.

Without a rule, choose "Transfer: <your card>" yourself on the row of the debit: the settlement is created in the same way.

- A debit dated before the opening date of the Card account creates nothing: it is already in the opening balance.
- A transfer to the card left "waiting" by an earlier version stays so: click its arrows icon ("Create the opposite transaction in the other account").
- The details of the purchases must come in a separate statement. If your bank only gives the total on the current account, do not create a Card account: [split](#split-a-transaction) this total between your categories.
- If the details and the total are both on the statement of the current account, each purchase would count twice: keep only the details, and delete the row of the total.
- The date of a purchase is the one given by the statement. Some banks put the date of the debit on all the purchases.
- A purchase that is refunded stays a refund, even if its amount is that of the debit: NovaCompte recognises the original purchase (same amount, same shop) and does not take it for the settlement.
- If the card statement writes the purchases without a minus sign, a warning is shown above the import preview. With a CSV file, tick "Reverse the signs" then "Read the file again". With another format, do not import the file: use the CSV of the bank.

#### If the card has a positive balance

A deferred debit card owes money, or nothing just after the debit. If its balance goes above zero after a settlement, the dashboard says so. Check in this order:

1. Is the card statement imported? If you import the current account first, the alert goes away with the purchases.
2. Does the "Opening balance" of the Card account hold, as a negative number, what was already spent on the opening date?
3. Is the settlement in the Card account twice, once created by NovaCompte ("Virement : <current account>") and once from the statement? This happens when the bank dates them more than 15 days apart. Delete the row that came from the statement, and keep the one of NovaCompte, already linked to the debit.
4. Did you delete the debit of the current account? Delete the settlement left in the Card account too.
5. Are the purchases positive in the Card account? Undo the import, then reverse the signs.

A refund received after the debit also gives a positive balance, until the next purchases: there is nothing to correct. For a prepaid card, click "This is normal": the alert does not come back for this card.

### Closed account

A closed account no longer counts in the present, but its past is kept:

- It disappears from the Summary, the available savings, the checks and the list of import accounts.
- Its transactions with no category no longer count in the uncategorised total (dashboard alert, checks and monthly review that Claude reads), as for an account [left out of the total](#leave-an-account-out-of-the-uncategorised-total): its "N to sort" pill stays, in grey.
- In Net worth, it counts up to the month of its last transaction (up to the day in the daily view), then not at all, even if it keeps a remaining balance.
- Its old transactions still count in the reports ("Include closed accounts" box of the pivot table, ticked by default).
- Its transactions can still be viewed in the Transactions tab, where it appears under "Closed accounts".

To reopen an account, untick "Closed account" in its form.

## Categories tab

Categories are used to know where the money goes. There are two levels: a **category** (Alimentation, "food") and its **subcategories** (Supermarché "supermarket", Restaurant). They are sorted by type: Expenses, Income, Transfers.

The **Transfer** type is for money that is neither earned nor spent: a loan received, the capital repaid in a monthly payment, an advance paid back to you. Transactions filed in a category of this type are left out of income and expenses everywhere: reports, dashboard, monthly review and Sankey, like transfers between accounts. For a monthly payment, split it: the interest as an expense, the capital in a category of the Transfer type. To see these transactions again in a report, untick "Exclude transfers": they are then counted as income or expense according to their sign.

- "Import the default categories" adds the list supplied with the program. Categories already present are not duplicated: you can click without risk. A category already there under a close name is recognised: capitals, accents, singular or plural ("Assurance" for "Assurances") and a few synonyms (Impôts for Impôts et taxes, Vêtements for Habillement, Frais de banque for Frais bancaires, Prêts for Emprunts, Voyages for Vacances, Médical for Santé). The supplied subcategories then go under yours, without creating a duplicate, and the message at the top of the page lists these matches ("Assurances = Assurance").
- Categories are sorted in alphabetical order, each followed by its subcategories.
- The "Filter categories" field keeps only the categories whose name contains the text typed. A subcategory that is found stays shown under its parent category; a parent category that is found shows all its subcategories.

Each row carries five icons:

- the list ("See the transactions") opens the Transactions tab filtered on this category, with the other filters (search, period) emptied;
- the pencil ("Edit") opens the filled-in form, at the top of the page. If you change the name, type or parent category of a category that automatic rules use (it or its subcategories), "Save" first shows the list of these rules: they will file their transactions in the changed category. "Save anyway" confirms, "Cancel" changes nothing;
- the box ("Archive") removes a category from the choice lists without deleting it: old transactions keep it. The same icon ("Unarchive") puts it back;
- the two arrows that join ("Merge") move everything that uses the category to another one, see [Merge two categories](#merge-two-categories);
- the bin ("Delete") deletes the category, after confirmation. The confirmation window says how many transactions and split parts use it: they become "No category". Deletion is refused, with a message, if the category has subcategories, if an automatic rule uses it or if it is held by the Loans tab. To keep the history, prefer "Archive".

### Merge two categories

When two categories mean the same thing (for example "Abonnement/factures > TV/cable" from the old Money tree and "Factures > Abonnement TV/cable"), merge one into the other:

1. Click "Merge" on the row of the category to remove.
2. The window says how many transactions, split parts, rules and remembered payees use it, and names the rules concerned.
3. In "Merge into", choose the category that replaces it (type part of its name to find it), then "Merge".

Transactions, splits, rules and the payee memory move to the chosen category, then the old one is deleted. A backup "avant fusion de catégories" ("before merging categories") is made just before (Settings > Backups). Only a category of the same direction (expense or income) that is not archived can replace it. A category that has subcategories cannot be merged directly: first merge each of its subcategories, then the category itself. "Crédits > Intérêts d'emprunt" (loan interest) and "Crédits > Assurance emprunteur" (borrower insurance) cannot be merged or deleted: the Loans tab writes the interest and insurance of your loans in them again every day, and would recreate them. You can, however, merge another category into one of them. You can rename or move them: the Loans tab recognises them whatever their name. Saved reports that filtered on the old category (included or excluded) then filter on the new one.

### Add a category or a subcategory

Open "Add a category or subcategory":

1. Enter the name and choose the type.
2. For a subcategory, choose its "Parent category". Leave "(main category)" for a top-level category.
3. The "Report group" (optional) groups several categories in the reports, for example "Logement" (housing) for Loyer (rent), Électricité (electricity) and Assurance habitation (home insurance).
4. The "Colour" is the dot shown in front of the category in the list.
5. Click "Save".

Claude can also give or change the colour of a category (ask for example "Make Alimentation green"). The colour is written `#rrggbb`; a badly written value is refused with a message, and Claude can remove the colour of a category. In the form, the "No colour" box (ticked by default for a new category) leaves the category without a colour; untick it to choose a colour.

### Export and import categories

The "Export / import" button opens a panel to save your categories to a file, or to replace them with those of a file. Example: install NovaCompte on a new database, then put your own categories back.

**Export.** Choose the format, then click "Download":

- **CSV**: opens in Excel, easy to edit. One row per category, with the columns, written in French, Type (DÉPENSES, REVENUS or TRANSFERTS: expenses, income or transfers), Catégorie (category), Sous-catégorie (subcategory), Groupe de catégories (category group), Couleur (colour, `#rrggbb`), Archivée (archived: `oui` for yes, or empty) and Nb opérations (number of transactions, for information, ignored on import);
- **JSON**: the complete copy, icons included.

**Import.** Choose a CSV or JSON file, then click "Analyse the file". Nothing is changed yet: NovaCompte shows what the import will do.

- The file prevails: it replaces all your categories.
- A category is recognised by its type, parent category and name, ignoring capitals and accents. A recognised category keeps its transactions; its group, colour and archiving take the values of the file.
- "New categories" and "Changed categories" list what will be created and changed.
- **Lost categories**: these are the categories of your database that are not in the file. They will be deleted. For each one, the table gives its number of transactions and rules, and a "Replace with" list:
  - a category of the file: its transactions, rules and the memory of descriptions move to that category;
  - "No category" (default choice): its transactions become uncategorised, and its rules are deleted, because a rule always needs a category.
- To save time, tick several rows (or the header box for all), choose a category in "For the ticked rows", then click "Apply to the selection".

Click "Import" and confirm. A backup of the database is made just before, and you can go back from the Settings tab. "Cancel" drops the analysis without changing anything.

If the file contains an error (unknown type, badly written colour, same main category name under two types), the message gives the row at fault and nothing is imported.

## Rules tab

A **rule** automatically gives a category to the transactions that match it, for example: description contains "TESLA" and memo contains "ABONNEMENT", then Voiture > Entretien (car > maintenance). The rules apply at each statement import.

The tab has four parts, chosen at the top of the page: "Rules" (the list and the editor), "Diagnostics" (conflicts and unrecognised descriptions), "Payees" and "Classifier".

### Create or edit a rule

1. Click "New rule", or the pencil of a rule in the list: the editor opens above the list, and its cross closes it. From the Transactions tab, the wand icon of a transaction pre-fills a rule.
2. Add one or more conditions ("Add a condition"): a field (Description, Memo or Raw description), a type of match ("contains", "is exactly", "starts with", "matches (regex)") and a pattern. All conditions must be true. "Description" is the description without its leading CARTE, PRLV or VIR, nor the dates: "CARTE" alone therefore does not find the card payments in it (use "Raw description"), but "CARTE DIFFEREE" does find a description that starts with these words. A regular expression whose evaluation could freeze NovaCompte (for example with a back-reference `\1` and several repetitions) is refused; an old rule in that case is no longer applied and the Rules tab says so under the rule.
3. If needed, limit the rule: "Direction" (expense or income), minimum and maximum amount, a single account.
4. Choose the category, or a transfer: the list contains a "Transfers" group with one "Transfer: <account>" entry per open account. A "transfer" rule makes each recognised transaction a transfer to that account (see [Choose a transfer](#choose-a-transfer)). The "Priority" decides between two rules that match the same transaction: the highest wins.
5. While you type, the preview shows how many existing transactions the rule recognises, how many have no category and how many would change. A transfer rule does not count the transactions of the account it targets: it cannot change them.
6. Click "Save".

A saved rule applies only to later imports. To apply it to the transactions already there: "Apply to uncategorised" (without touching the transactions already sorted) or "Apply to all".

### Manage rules

- The list can be filtered by text or by category. The "Transactions" column shows how many transactions each rule recognises.
- The "Active" switch enables or disables a rule without deleting it.
- The bin deletes the rule, after confirmation. Transactions already categorised keep their category.

### Rules suggested by Claude

If Claude is connected, it can suggest rules. They appear at the top of the "Rules" part, in "Suggested rules", with the reason given. "Enable" puts it into service, "Reject" discards it. "Enable all", at the top of the block, puts all suggested rules into service at once, after confirmation. An enabled rule serves for the next imports; to re-sort the transactions already there, open it with "Edit" and use "Apply". A number on the Rules tab signals the waiting suggestions.

Claude can also correct an existing rule, but only with your agreement in the conversation: change it (for example make it target another category when you tidy your categories), disable it or delete it. Each time it gives the reason, which is added, with the date, to the note of the rule ("11/12/2026, Claude : désactivée. Prêt soldé", meaning disabled, loan paid off): you read it on the card of the rule. A disabled rule can be enabled again here; before a deletion, a backup of the database is made. Transactions already categorised by the rule do not change. Claude can neither enable a rule nor apply it to transactions: that remains for you to do, here.

### Conflicts and unrecognised descriptions

In the "Diagnostics" part:

- "Conflicts between rules" lists the transactions recognised by several rules that give different categories, and the rule that wins.
- "Unrecognised descriptions" lists the frequent descriptions that no rule recognises: a good starting point for creating new rules ("Create a rule").

### Classifier

When neither a rule nor your past choices recognise a transaction, the classifier guesses the category from the words of the description and memo, learning from your transactions already categorised. Everything happens on your computer. It works only from 20 categorised transactions. It stays silent for a description that, on this account, is more often a transfer than a categorised transaction: it does not learn from transfers and would take yours for an expense with a similar description. The row then stays without a category; to make it a transfer as soon as it is imported, create a transfer rule. Its settings are in the "Classifier" part.

- "Suggestion threshold": below this confidence (between 0 and 1), the classifier says nothing; above it, it suggests the category in "To review".
- "Automatic application threshold": above it, it applies the category directly. 1 means never: everything goes through "To review".
- "Evaluate the classifier" shows, for several thresholds, what share of transactions it could sort (coverage) and how accurately (precision).

### Payees

The "Payees" part lists the descriptions (payees) of your transactions: number of transactions, total, last date, number of accounts and most frequent category. The filter field narrows the list; beyond 1000 descriptions, a message invites you to refine the search.

- **Create a rule**: "Create a rule" opens the rule editor pre-filled for this description (see [Create or edit a rule](#create-or-edit-a-rule)).
- **Rename**: tick a description, enter the new name in "New name", then "Rename / merge the selection".
- **Merge**: tick several descriptions that mean the same payee (for example "CARREFOUR 123" and "CARREFOUR MARKET"). The first one ticked suggests its name, which you can change. After confirmation, all their transactions take that name.

## Transactions tab

The list of transactions of an account, the most recent first, 100 per page (Settings > Display lets you put them at the bottom of the last page, as in Money). At the bottom right of the table, "Per page" lets you show 100, 200 or 500 (the choice is remembered, also in the database: it comes back each time you open NovaCompte), and the arrows go to the first, previous, next and last page. The table takes the height of the window and its header stays visible when you scroll. At each change of account, filter or sort, the list goes to the most recent transaction: the first row of the first page, or the last row of the last page if you chose the Money-style display.

At the top, choose the account (or "All accounts", see [Search all accounts](#search-all-accounts)), then filter if needed:

- by category, or "(uncategorised)" to keep only the transactions with no category (transfers and split transactions excluded), or "(waiting transfers)" for the transfers still waiting for their opposite transaction. In "All accounts", "(uncategorised)" leaves out the accounts marked "Leave out of the uncategorised total", like the dashboard counter;
- by text ("Search" looks in the description and memo, ignoring accents and capitals);
- by period: "All dates", or the same choices as the Reports tab (current month, previous month, current or previous quarter, current or previous year, last 12 months). They cover exactly the same days as in the reports: a "current" period stops today, the "Last 12 months" are the 12 full months before the current month. "Custom range" shows two date fields (from, to).

As soon as a filter is set, the "Clear filters" button removes them all at once (the chosen account stays).

Throughout the application, a filter or search field that contains text shows a cross on the right: it empties the field. This is the case here for "Search", and also for the filters of the Accounts, Categories and Rules tabs, the list of payees and the help search.

As in Money, the amount is split into two columns, **Expense** and **Income**, and the **Balance** column gives the balance of the account just after each transaction, worked out on the whole history of the account, transfers included. It lets you check line by line that it matches the bank statement. With a filter, each row keeps the true balance of the account on its date. For several transactions on the same day, the order is that of entry or import. The Balance column appears only for a single account, sorted by date.

### Sort the list

Click the heading of a column to sort: **Date**, **Description** (alphabetical order), **Category**, or **Expense** / **Income** (by amount, from the largest expense to the largest income). A second click reverses the order; a small arrow shows the current sort. The sort covers all transactions, not only the page shown: page 2 continues page 1. The tables of the Rules tab (rules, conflicts, unrecognised descriptions, payees) and the import history sort in the same way.

### Edit a transaction

Each box of the row can be edited directly: date, description, category, memo, expense or income. The change is saved as soon as you leave the box, and a message confirms it. Leaving a box without changing anything saves nothing. A date whose year is not between 1900 and 2200 is refused: it is a typing error.

The **Expense** and **Income** boxes are locked, so that a click or a few keys typed in the wrong place do not change an amount. To edit them: double-click, click (or tap on a phone) the already selected box a second time, or press Enter. The box gets a frame and its amount is selected. Enter saves, Escape drops the entry and restores the old amount. Typing in a box that is still locked simply shows a reminder.

The amount is written without a sign, with a comma or a dot (`21,20` or `21.20`): the column gives the direction. Typing an amount in Expense makes it an expense, in Income it makes it money in. An unreadable amount is refused and the old value is restored.

To avoid a column error, NovaCompte asks for confirmation before changing the direction of a transaction (an expense that would become income, or the reverse), before setting an amount to zero and before changing the amount of a transfer. The default button of the dialog is "Cancel": so Enter confirms nothing by mistake. For a linked transfer, the opposite transaction takes the opposite amount, so that both sides stay in agreement. After each change of amount, the message "Transaction updated" offers for a few seconds a "Cancel" button that restores the old amount.

### Choose a category

Click the Category box: the list opens, each category followed by its subcategories, indented. Type a few letters, anywhere in the name and without worrying about accents or capitals: "pisc" finds "Logement > Piscine" and "Logement > Pret Piscine". The parent category stays shown above the subcategories found, and typing the name of a parent category shows all its subcategories. The up and down arrows move in the list, Enter chooses, Escape cancels. The same list is used for the category filter, the split, manual entry, the suggestions to review and the rule editor.

When you choose a category for a transaction, NovaCompte remembers the link between that description and that category. At the next imports, it will give the same category to the same description.

A small letter next to the category shows where it comes from (hover over it for details): R rule, M memory of your choices, C classifier, U manual choice, I imported file, V validated suggestion.

The wand icon of a row ("Create a rule from this transaction") opens the Rules tab with a rule pre-filled from this transaction (see [Rules tab](#rules-tab)).

### Choose a transfer

To say that a transaction is a transfer to another of your accounts, open its category list: the "Transfers" group offers one "Transfer: <account>" entry per open account (except the account of the row). A transfer has no category: that of the transaction is erased.

There are two cases, depending on what the other account contains:

- **The opposite transaction already exists** (opposite amount, at most 3 days apart, 15 with a Card account): the two are linked. The message "Transfer linked to the opposite transaction" confirms it.
- **It does not exist yet**: a window "Create the opposite transaction?" immediately offers to create it in the other account. It adapts to that account:
  - **it has never received a statement** (no file imported): "Create" is the default button. The opposite transaction is created on the same date, with the description "Transfer: <account of origin>", and the two are linked;
  - **it is a Card account and the transaction is a debit**: no window, the settlement is created at once (see [Deferred debit card](#deferred-debit-card));
  - **it receives statements**: the window warns that the transaction will arrive with the next import. The default button is "Leave it waiting"; "Create it anyway" remains possible: at the next import, the statement line will take the place of the created transaction (status "Transfer already entered"), with no duplicate.

With "Leave it waiting" (or the Escape key), the transaction becomes "waiting" (orange pill). At the next import of the other account's statement, NovaCompte links it by itself. The dashboard shows how many transfers are waiting. On a waiting row, the arrows icon ("Create the opposite transaction in the other account") reopens the same window.

An account "receives statements" as soon as a QIF or OFX file has been imported into it. Taking over a whole Money file does not count: it brings the history of all accounts, not a statement.

To undo a transfer, choose "(no category)" or a real category in the list: both sides are unlinked and become ordinary transactions again; nothing is deleted. Changing the amount on one side also changes the other (opposite amount), after confirmation. The date and description change only the side you edit: each account keeps its own version.

A closed account is no longer offered in the list or in the rules. Transfers that already link to it are still shown as they are. You can no longer add a transaction to it by hand (the server refuses it too); its existing transactions can still be edited, and a statement import remains possible to complete its history.

### Split a transaction

A transaction can cover several categories, for example a supermarket receipt with food and cleaning products. This is the **split**.

1. Click the split icon of the row (two arrows that separate).
2. For each part, choose a category and enter an amount (and a memo if you want). "Add a row" adds a part, the cross removes one.
3. The total shown must be equal to the amount of the transaction, to the cent.
4. Click "Save the split".

The amount of a split transaction cannot be changed directly: its parts would no longer be right. Open its split, remove all rows with the cross and save (the split disappears), change the amount, then split it again.

The split icon of a split transaction is coloured, and its category can no longer be changed directly: the reports use the parts.

A transfer cannot be split: first give it a category (it becomes an ordinary transaction again), then split it.

If Claude is connected, it can also read and change a split at your request, after showing you the parts before and after (see [What Claude can do](#what-claude-can-do)).

A part with no category (from an old Money file, for example) does not count in "to sort", because the split transaction is no longer "uncategorised". The checks that Claude reads report it: ask it "which splits have a part without a category?", then reopen the split to give it one.

### Add a transaction by hand

Click "New transaction" at the top right, fill in the date, the description, the amount (negative for an expense), and optionally the memo and the category, then "Add".

To enter a transfer to another of your accounts directly, choose "Transfer: <compte>" in the "Category" list of the form (group "Transfers", below "(no category)"; type "PEA" for example to find it). The transaction is created and then treated like a transfer chosen on a row. It is linked to the opposite transaction if that already exists. Otherwise the "Create the opposite transaction?" window offers to create it or to leave the transfer "waiting" (see [Choosing a transfer](#choose-a-transfer)). The list offers the open accounts, except the one you are entering in.

### Confirm the suggestions

Two sources can suggest a category without applying it: the **classifier** at import (see [Rules tab](#classifier)), and Claude if it is connected (see [Settings tab](#settings-tab)). The "To review (N)" button, at the top right, shows the number of suggestions waiting; this number also appears in the menu, next to Transactions.

1. Click "To review".
2. For each row, read the suggested category, its source (Claude or Classifier) and the reason. You can choose another category in the list, or, at the bottom of the list, "Transfer: <compte>" if the transaction is really a transfer to one of your accounts (type "PEA" for example to find it). Accepting a transfer links it to the opposite transaction if that already exists, otherwise it waits for the import of the other account, as in the grid.
3. Click "Accept" or "Refuse". "Accept all" accepts all the suggestions at once, after confirmation.

### Confirm the probable transfers

NovaCompte spots pairs of transactions that look like a transfer between two of your accounts: one contains the word VIR, the other is in another account, with the opposite amount, at most 3 days apart. A transaction whose description contains the word CARTE is never suggested: a card payment to a shop is not a transfer, even if a refund of the same amount arrives the next day. Accounts [tracked separately](#account-tracked-separately) are never included, nor are split transactions. The "Probable transfers (N)" button, at the top of Transactions, gives their number; the dashboard alert also leads there.

1. Click "Probable transfers".
2. Each row shows the date, the account the money leaves and its description, the account it arrives in and its description, the amount and the difference in days.
3. Click "Link" to make it a transfer: both transactions lose their category and are linked, as if you had chosen "Transfer: <compte>".
4. Click "Not a transfer" if they are two unrelated transactions (two payments of the same amount by chance): the pair is never suggested again, and nothing changes in the transactions.

A transfer linked by mistake is undone like any other, by giving it a category (see [Choosing a transfer](#choose-a-transfer)).

### Delete a transaction

The bin icon on a row erases the transaction, after confirmation, with its split and its category suggestions. If it was a transfer, the linked transaction in the other account remains a transfer **waiting** for the account of the deleted transaction: importing that account's statement again links it again. To make it an ordinary transaction, give it a category.

### Flag a transaction "!" to come back to it

When you have a doubt about a transaction (unknown purchase, possible error, question to ask someone), flag it so that you can find it later:

1. Click the exclamation mark at the end of the row.
2. Type a short note if you like (at most 200 characters, for example "my daughter's purchase?"), then "Flag" or Enter.

The row takes an orange tint and its exclamation mark stays visible; hover over it to read the note again. Tick "Flagged" in the filter bar to see only the flagged transactions (in one account or in "All accounts"). To remove the flag, click the exclamation mark again: the note appears, "Remove" deletes the flag and the note. The flag changes nothing else in the transaction.

If Claude is connected, it can also flag a transaction or find the flagged transactions (ask for example "Flag the PayPal payment of 2.99 of 2 November, I have to ask my daughter").

### Tick a transaction

The first column shows whether the transaction has been checked against the bank statement (the **ticking**):

- empty: not ticked;
- "c": ticked;
- "R": reconciled (see [Bank reconciliation](#bank-reconciliation)).

Click the dot to tick or untick the transaction. Unticking a reconciled transaction asks for confirmation. The ticking in a QIF file from Money or from the bank is kept at import.

### Bank reconciliation

**Reconciliation** checks that the account agrees with the bank statement, then locks the checked transactions.

1. Choose an account (not "All accounts") and click "Reconcile".
2. Enter the "Statement date" and the "Statement balance" given by the bank (for example `1234.56`). The panel reminds you of the balance already reconciled and of the last reconciliation.
3. The list shows the unreconciled transactions up to that date; those already ticked are checked. Tick those that appear on the statement. The box at the head of the column ("Tick all") ticks or unticks the whole list at once; it looks half ticked when only part of the list is.
4. "Total ticked" adds up the ticked transactions; "Difference" is the gap with the statement balance.
5. When the difference is zero (to the nearest cent), click "Finish reconciliation": the ticked transactions change to "R". "Cancel" closes the panel without changing anything.

If the difference does not come down to zero, look for a transaction that is missing, entered twice or has the wrong amount.

### Search all accounts

Choose "All accounts" in the list of accounts to look for a transaction without knowing which account it went through.

- An "Account" column is added and an "Amount" field appears.
- The amount is searched exactly, to the cent, ignoring the sign: `21.20` finds expenses and income of 21.20 €. Write `-21.20` to keep only expenses, `+21.20` for income.
- The category, text and date filters also apply.
- The rows are edited as usual. Splitting, adding a transaction and reconciliation require you to choose an account.

## Reports tab

The "Reports" tab produces your reports. It has three views: "Pivot table", "Net worth" and "Review".

### Pivot table

A table that adds up the amounts according to what you choose as rows and columns.

1. Choose the "Period": current month, quarter, year, last 12 months, all, or "Custom range" (two dates).
2. Choose the "Rows": categories as a tree, category, subcategory, category group, account, person, account type, availability or **payee**.
3. Choose the "Columns": none, month, quarter, year, account, person, account type or availability.
4. If you like, "Compare with" the previous period or the same period of the previous year: the table adds the difference in euros and as a percentage.
5. Filter if necessary:
   - "Direction": expenses, income or both;
   - "Small amounts (%)": see below (1% by default, 0 to show everything);
   - "Text": a word from the description or the memo;
   - minimum and maximum amount;
   - accounts, people, account types, availabilities, categories to keep or to exclude (tick boxes; nothing ticked means everything);
   - "Exclude transfers" (ticked by default, so as not to count twice the money that moves from one account to another): leaves out transfers between accounts and transactions filed in a Transfer category;
   - "Include closed accounts": when unticked, closed accounts also leave the "Accounts" list;
   - "Gains and losses on securities": see below.
6. Click "Run".

The tick lists adapt to what you tick:

- As soon as a person is ticked, the "Accounts" list shows only the accounts of that person (or of those people): another person's account would give an empty report. Accounts that leave the list are unticked. If nothing is left, the list says so: first link the accounts to their holder in the Accounts tab.
- The same applies to "Account types" and "Availabilities": the "Accounts" list keeps only the accounts of the ticked type and availability. These filters combine: with "Savings account / available savings" and "Available savings" ticked, only the accounts that are both are kept.

The type and the [availability](#availability) are those on the sheet of each account (Accounts tab):

- The "Account types" list shows the types used by at least one account. Tick "Savings" for example for a report of the interest received on all your savings accounts, without ticking them one by one: a savings account opened later will be included automatically.
- The "Availabilities" list offers "Current account", "Available savings", "Locked savings", "Investments" and "Not set" (accounts whose availability is empty).
- In "Rows" or "Columns", "Account type" and "Availability" add up the transactions of the accounts of each type or each availability. The columns by availability follow the order of the account sheet, from the most available to the least available.
- What counts is the account sheet as it is today, for the whole period: if you change the type or the availability of an account, its old transactions change row too.
- The "Categories" and "Exclude categories" lists have a "Search..." field at the top. Type any part of the name, without worrying about accents or capitals: "pisc" shows "Logement" (housing), "Piscine" (swimming pool) and "Pret Piscine" (pool loan). A subcategory that is found keeps its parent category above it, and the name of a parent category shows all its subcategories. The search only changes what is displayed: boxes already ticked stay ticked.

A report covers a single currency, because NovaCompte keeps no exchange rates. With accounts in euros and others in dollars, it counts the accounts in euros, and the line with the dates says so: "Amounts in euros. Accounts in USD are not counted." To read the dollars, tick only the dollar accounts in the "Accounts" list: the report is then in dollars. The same applies to the charts, the Sankey and the dashboard blocks.

The table is divided into two blocks, as in Money:

- **Income** at the top, with its "Total Income" row;
- **Expenses** below, with its "Total Expenses" row. Expenses are shown as positive amounts there;
- the last row, **Balance**, is income minus expenses.

So that the table can be read at a glance:

- each block has its colour, green for income and orange for expenses: a bar in the margin and every other row lightly tinted;
- the **Total** column has a blue tint over its whole height;
- the "Total Income" and "Total Expenses" rows are in bold on a grey background, and the **Balance** is separated from the rest by a space;
- a zero amount leaves the cell **empty** instead of showing 0.00. A click on an empty cell still opens its details: a zero can be an expense and its refund;
- the table does not spread over the whole screen: it takes the width of its columns.

The table blocks on the dashboard have exactly the same presentation.

A transaction goes into the block of its category (income or expense). Without a category, its sign decides. With "Direction" set to expenses or income, there is only one block.

**Small amounts**: in each block, the rows that weigh less than the chosen percentage of the block total are grouped into a "Small amounts" row, at the end of the block. Example: with 1% and 57,000 € of expenses over the year, any category under 570 € can go there. The "Small amounts" row itself stays under this percentage: the smallest rows go in first, and grouping stops before their total reaches the limit (570 € in the example). The other small rows stay visible. Click the arrow of "Small amounts" to see what it contains. In tree view, a category is grouped whole, with its subcategories. At least two rows are needed for grouping. "(uncategorised)", "(unknown category)" and "(others)" are never grouped, so that they stay visible.

**Gains and losses on securities**: when ticked, this box adds two rows computed from the prices of the Investments tab, without entering anything: "Gains on securities" in Income and "Losses on securities" in Expenses. They say, month by month, what your securities have gained or lost in value (new prices, buying and selling fees, difference between a sale and the last price, statements). The detail of each amount is in the [Changes](#changes) view of the Investments tab.

- This is not money received or spent: the balance of your accounts does not depend on it. The box is unticked by default, and a saved report without it does not change.
- Dividends and interest from securities are not included: they are already income, present in the report with or without the box.
- The first price of a security added with a cost but without a price does not count as a gain: see [Security added without a price](#security-added-without-a-price-the-first-price-does-not-count).
- With rows by category, subcategory or group, these are two rows; in tree view, each has one sub-row per security. By account, by person or by payee, the amounts join the row of the account, the person or the security. These two rows never go into "Small amounts".
- The account, person, direction, amount and text (name of the security) filters apply to them; the category filters do not: only the box decides.
- The same calculation applies to the compared period, the chart (Sankey included), the CSV export and the dashboard blocks.
- A click on an amount in these rows lists its changes: security, cause ("Purchase + price" when a price was saved on the day of a purchase), old and new price. The name of the security opens its sheet, where a wrong price can be corrected or deleted: when you close the sheet, the table is run again if a price has changed. The name is greyed out when the price is that of a purchase or a sale: it is corrected on that movement, in the Investments tab. "See the journal", present only on an amount that contains changes in securities, opens the Changes view on the same month and the same accounts (those of the row or column clicked).
- With the box ticked, the "All" period starts at the first movement of securities if it is older than the first bank transaction, as in the Changes view.
- If until now you entered an adjustment by hand (gains or regulation category) at each update, stop for the accounts whose securities are tracked in Investments: otherwise the two add up in the pivot table. Your old adjustments stay in the history as they are.
- A month without a new price shows 0 for that security: the change falls in the month when the price is saved.

**Loan capital repaid**: when ticked, this box says how much money really left your accounts in the month, loans included. A monthly payment linked to a loan of the [Loans](#loans-tab) tab is a transfer to the Loan account: with "Exclude transfers", only its interest and insurance count as expenses, and the capital repaid appears nowhere. The box adds the "Capital repaid" row under the "Crédits" (loans) category, next to the interest and the insurance: the three make up the monthly payment.

- What counts is the account that pays. A monthly payment paid from an account in the report goes in whole (capital, interest, insurance); a monthly payment paid from another account, for example the joint account for a loan tracked separately, does not go in at all, even if the Loan account belongs to you. Without the box, the interest follows the Loan account, as before.
- The three amounts are dated on the day of the payment, not of the instalment: the monthly payment falls in the month when the money left.
- A payment with no instalment within 20 days (early repayment, duplicate payment) counts in full as capital. A click on the amount of the row lists the payments, and marks it.
- The insured share of a loan changes nothing here: it applies only to net worth. An adjustment of the capital owed is not affected.
- For months before the payments were linked, a monthly payment that remained a simple expense (for example in a "Mouvements de dettes" (debt movements) category) counts as before, only once.
- The box requires transfers to be excluded: otherwise it is greyed out. It is unticked by default, and a saved report without it does not change. The same calculation applies to the compared period, the chart (Sankey included), the CSV export and the dashboard blocks.

When the table has period columns (month, quarter, year...), the "Total" and "Monthly avg." columns are separated from the periods by a vertical line and lightly tinted. A table wider than the screen scrolls sideways: as long as the bottom of the table is below the edge of the window, a horizontal scroll bar stays stuck to the bottom of the screen, with no need to go down to the table. The same applies to the Net worth table. With "categories as a tree" rows, all the names of the same level start at the same place, whether or not they have an expand arrow.

Below the table, the "Chart" card draws the report. Its list offers the same displays as the dashboard (bars, line, areas, doughnut, key figure, Sankey, depending on the report, see [The displays of a report](#the-displays-of-a-report)): try them here before sending the report to the dashboard.

- **See the details**: click an amount, including "Small amounts", a block total or the balance. The list of the transactions that make it up appears, with their original sign (an expense stays negative); "Close" closes it.
- **Export**: "Export CSV" downloads the table (`etat.csv`), directly readable in Excel, with the same blocks, totals and balance as on screen.
- **Favourites**: at the top of the page, enter a name and click "Save" to find this setting again later. A click on a favourite reloads it and runs the table; its cross deletes it, after confirmation. If you change a loaded favourite and save it under the same name, it is updated.
- **Send to the dashboard**: enter a name, choose the display in the "Chart" card ("Table only" to send the table), then click "Send to the dashboard". The report is saved as a favourite and a block is added at the end of the dashboard.
- **Dashboard reports**: a favourite shown on the dashboard is hidden from the list, so that you do not change it by accident. Tick "Show the dashboard reports" to see them; they are labelled "Dashboard". Saving over such a favourite asks for confirmation, because its block changes too; deleting it also removes its block.

### Net worth

The change in the value of your accounts over time, day by day or at the end of each month. At today's date, the total is the same as the "Total net worth" of the dashboard.

1. Choose the "Period": last 2 years (by default), last 5 years, last 12 months, current or previous year, current or previous quarter. The "From" and "To" dates fill in and the result appears. For other dates, type them: the period then changes to "Custom range".
2. Choose "Group by": total, account, person, account type or availability.
3. Choose the "Step": day (by default) or month. Your choice is remembered.
4. To see only some accounts, use the same lists as in the pivot table: "Accounts", "People", "Account types", "Availabilities". Nothing ticked: all your accounts.
5. If you have typed dates, click "Show". The other choices apply immediately.

**Choose the accounts.** The lists combine: the person "Camille" and the type "PEA" give Camille's PEA (share savings plan). The "Accounts" list shows only the accounts from the other lists. When you tick accounts, a single one gives one line, several give one line each, plus the total. The "N accounts counted" button gives their names: those that count at some point in the period. "Erase everything" empties the lists.

[Accounts tracked separately](#account-tracked-separately) (joint account, a child's account, their loans) have their own setting, "Accounts tracked separately":

- "Without" (by default): the same net worth as the dashboard;
- "With": your accounts and the accounts tracked separately;
- "Only": the accounts tracked separately, without yours.

A ticked person or account takes precedence over this setting, which turns grey: its accounts are always shown, even if tracked separately or closed.

**Day by day.** The line goes up and down in steps: each step is a transaction, or a price that you have saved. Between two saved prices, the value of the securities does not move: NovaCompte invents no price. With a single line, the highest and lowest points are written on it. The tooltip of a day gives its value and the change of the day.

Below the line, the list gives the transactions of the period, from the oldest to the most recent, with the balance after each one. The last balance of a day is the value of the line on that day. At the top, "Change" is the difference between the opening balance (the evening before the first day) and the closing balance. Three kinds of rows in italics are not transactions:

- "Securities: change in value": the effect, that day, of a new price, a purchase or a sale of securities, fees included;
- "Opening of the account": the starting balance, with the transactions dated before the opening;
- "Closed account": the remaining balance that leaves the total.

To look more closely at one area:

1. Drag the mouse over the line, from the start to the end of the area. You can also turn the wheel while holding the Ctrl key, or spread two fingers on a touch screen.
2. The list and its opening and closing balances follow the area.
3. Click "See all" to go back to the whole period.

A click on a day of the line brings the list to that day.

**By month.** The line has one point per month end, and a table gives the amounts. At the top of the table, "Change" starts from the balance of the evening before the period: for the current year, 31 December. January is therefore counted, although the first row of the table is 31 January. The "day" step and the [Review](#review) give the same change.

"Export CSV" saves for Excel what the page shows below the line: all the transactions of the displayed area, or the table of month ends.

The chart draws at most 8 lines, plus the total: beyond that (for example by account), the accounts with the smallest balance at the end of the period are added together in a grey "Others (N)" line. The table keeps one column per account.

By month, the point for the current month gives the value at today's date: a transaction dated later is not in it. Day by day, it appears on its date if the period goes that far. Only accounts in euros are drawn (or in the currency of most of your accounts, if none is in euros); a line below the title names the currencies left out.

An account counts only from its opening date. A closed account counts until the month of its last transaction (until the day of that transaction in the day view), then not at all; it never counts in today's value. A shared loan counts for its insured share, written next to the name of the account in the list.

This total cannot be compared with the "Balance" of the pivot table. The Balance adds up the income and expenses of a period. Net worth is the value of your accounts on a date. For example, the capital repaid on a loan can be an expense in the pivot table, although it does not change your net worth: the account goes down, and so does the debt.

### Review

The review sums up a period on a few pages, ready to print or to keep as a PDF: review of the year, file for the bank, a catch-up as a couple.

1. Click "Review", at the top right of the Reports tab.
2. Choose the "Period" and the "Accounts": yours, with the [accounts tracked separately](#account-tracked-separately), or those of one person.
3. Choose a "Template", or tick the areas to show yourself. The page changes immediately.
4. Write, if you like, a title and a note at the top.
5. Click "Print or save as PDF". In the print window, choose your printer or "Save as PDF".

Your choices are remembered for next time. The templates:

| Template | What it keeps |
| --- | --- |
| Complete | All the areas |
| For the bank | Key figures, safety cushion and fixed costs, net worth, income and expenses, loans |
| For a couple | Everyday money: without safety cushion, net worth, investments or loans |
| Investments only | The investments, nothing else |

The areas:

| Area | What it shows |
| --- | --- |
| Highlights | The sentences to read first: net worth, expenses, securities, savings, uncategorised transactions |
| Key figures | Net worth at the end, income, expenses, what is left, why net worth changed and where the money kept went |
| From one year to the next | Income, expenses, what is left and net worth of your last five years, the current one included |
| Safety cushion and fixed costs | How many months your available savings cover, what leaves each month whatever happens |
| Net worth | The line day by day, then each account at the start and at the end of the period |
| Income and expenses by month | A chart and a table; beyond 24 months, one row per year |
| Categories | Expenses and income by category, with their share of the total |
| Largest expenses | The 10 largest expenses, one by one |
| Subscriptions and bills | The payments followed in the [Subscriptions tab](#subscriptions-tab) and their cost per year |
| Investments | What each account received and earned, the securities from best to weakest, what is worth a look |
| Loans | Still to repay, capital repaid and interest over the period |

**Why net worth changed**: the change is the sum of three causes. "Income minus expenses" is what you have kept. "Gains or losses on securities" comes from the prices. "Other movements" is neither income nor an expense: a transfer to an account not counted in this review (the joint account, for example), the capital of a loan, an account opened with a balance.

**Where the money kept went**: what is left, split by the [availability](#availability) of the accounts. The rises and falls of securities are not in it: that is not money you put in. "Loans repaid" is the capital given back to the bank. A negative amount is money taken out of these accounts.

**Safety cushion**: the available savings, divided by what leaves in an ordinary month of the period: expenses, loan instalments and money sent to an account not counted in this review. At least one account must have the availability "Available savings". Fixed costs add up the instalments of your loans and your followed payments. A loan also followed as a subscription would count twice: keep it in only one of the two.

**Securities, from best to weakest**: performance counts the price and the dividends, over the period. A purchase during the year does not change it: it tells what the security did, not how much you put in. The purchases, sales and fees of a day count at the price of that day. The difference reads in points, against the average of your securities. To compare with something else, choose a security in "Compare securities with", for example a World ETF that you hold or whose price you enter. A security bought or sold along the way is compared over the days you had it.

An empty cell means "unknown": no price entered during the period. "Price too old" points out a price more than a month old at the start or at the end: the performance is then approximate. A euro fund has no price; its performance appears once its interest is entered over the period, and it is left out of the average.

**Worth a closer look** shows facts, never advice to buy or sell.

**Compare with the year before**: the same period, one year earlier. The comparison does not appear if your transactions do not cover the start of that period: a half-filled year would give false increases.

A period in progress stops at today. The amounts are in a single currency; accounts in another currency are named at the top, not counted. If the amounts are hidden (privacy mode), they are blurred on paper too. A saved PDF is not encrypted: keep it in a safe place.

## Investments tab

The "Investments" tab holds the securities of your accounts (shares, ETFs, funds, bonds, euro funds): how many you have, their price, their value and their gain. The value of the securities goes into the account balance, the dashboard and the net worth trend. Everything works without the internet: you enter the prices. If you wish, the application can also read prices online (see below).

### Track an account

Choose an account in "Track the securities of another account", then click "Follow". You can also tick "Track the securities of this account" in the Accounts tab. The account must be in euros.

To stop following an account, open it and click "Stop following" (or untick the box in the Accounts tab). This is refused as long as the account has movements of securities (purchase, sale, statement): delete them first in its "History" view. The account and its transactions stay in the Accounts tab.

The home page lists your accounts: number of securities, cash, total value, gain, returns (see "Valuation") and date of the last update. "To refresh" marks an account with no update for more than 31 days. Click an account to open it.

Above, tiles give the totals of the open accounts: total value, securities, cash and gain. The gain adds up only the accounts whose cost is known; if some are missing, the tile is called "Gain (partial)" and its tooltip names the accounts left out.

Below the tiles, choose the "Accounts" view (the list above) or "Returns": one row per open account with the value of its securities, the change over the week, 4 weeks, 3 months, the current year, 1 year and 3 years, the total return and the annual return. The Total row covers all the securities of all the accounts at once: it is not an average of the accounts. An empty cell means that no price is close enough to the start of the period. Click an account to see the detail by security.

For the detail of an account (returns by security, history, journal of changes), open it and choose the view at the top: Securities, Valuation, Returns, Cash, History or Changes. The "Changes" button on the home page gives the journal of changes for all the accounts.

### All the securities

The "Securities" button on the home page lists all the saved securities, even those that appear on no statement: name, symbol, ISIN code, kind, accounts where they appear and use (movements, income). The name opens the sheet of the security. The bin icon deletes a security that has neither movement nor income, for example a security created by mistake; it is greyed out for the others.

### Enter a statement

This is the main action: have the bank statement in front of you.

1. Open the account, "Securities" view, and choose the date of the statement.
2. The first time, click "Add a security" for each line of the statement (name, kind, optional ISIN code). As soon as two letters are typed in "Name of the security", a list offers the securities found on Yahoo Finance (name, symbol, market): choosing one fills in the name, the kind and the listing (a price in dollars is converted into euros, see below). The ISIN code is filled in too: the one you typed, or, for a Euronext market (Paris, Amsterdam, Brussels, Lisbon, Oslo), the one given by the Euronext site. Elsewhere (funds, other markets), enter it by hand. A security sheet without an ISIN but with a Euronext listing offers its ISIN in the same way: save to keep it. Nothing found, or no internet: simply keep what you typed. Only the text typed and the symbol chosen go over the internet (Yahoo, Euronext). The same help is offered for a new security in Purchase. If the chosen security is already among your securities (same symbol or same ISIN), NovaCompte selects it instead of creating a second one and announces it with "Already in your securities". When the statement is dated today, the price read online for the chosen security is prefilled in its Price box, in orange like a typed entry: check it, it is saved only with "Save the statement". For a statement of another day, the box stays empty, because the online price is today's.
3. Correct the count and the price of what has changed. The total cost is optional: it is what the security has cost you in all, and it is used to compute the gain. Without it, the gain stays empty.
4. Click "Save the statement".

When the statement brings in a security that the account did not hold, NovaCompte asks whether it is a starting position. If so, save: its value is added to your net worth, without counting in the [changes](#changes) or moving the cash. If you have just paid for it with the cash of the account, cancel and enter a purchase.

A changed count becomes a statement at that date, with no effect on the cash: this is how you record fees taken in units, free units, employer matching, a reinvestment or a split. A difference of more than 20% is pointed out to you before saving. A price applies to all the accounts that hold the security.

A euro fund is always worth 1.00: the count is the amount in euros. "No price" marks a security that counts at its cost, for lack of a price.

### Refresh all the prices

On the home page, "Refresh all the prices" shows all the securities held on a single screen. Choose the date, fill in the prices that have changed, then "Save the prices". A price cannot be dated in the future. For a bond quoted as a % of the nominal value, you can type the price of the statement as it is (103.85): it is saved divided by 100 (1.0385).

### Online price

On the "Refresh all the prices" screen, the "Online price" button reads the last price of each security held on Yahoo Finance. Only the codes of the securities (ISIN, symbol) go over the internet, never your amounts or your accounts.

The list shows, for each security, the price read, its date and the difference with the last saved price ("Change" column, in green when the price rises, in red when it falls):

| Status | Meaning | Ticked at start |
| --- | --- | --- |
| OK | recent price, close to the previous one | yes |
| To check | price more than 7 days old, older than the last saved price, or difference of more than 20% | no |
| Already saved | this price is already recorded at that date | cannot be ticked |
| Error | unknown symbol, or price in a currency whose exchange rate cannot be found | cannot be ticked |

Tick what you keep, then "Save the ticked prices": each price is saved at its own date, that of the last quotation given by Yahoo (the day before for a fund quoted once a day). Securities without a listing are listed separately, and euro funds are never concerned. The prices are requested at the same time for all the securities: without a connection, the message arrives within a few seconds.

A price in another currency (an American share in dollars) is converted into euros at the last exchange rate known to Yahoo. The note gives the calculation, for example "Converti : 400,00 USD x 0,9142" (converted). It is approximate: the rate is slightly delayed and it is not your bank's rate. For a price directly in euros, rather choose a European market (see below).

### Listing

To read a price online, a security needs its listing (its Yahoo symbol, for example the Paris one). In the security sheet, the search by ISIN offers the markets found; "Choose" reads the price on the market and keeps it; a price in another currency is shown converted into euros at the rate of the day (for example "400 USD x 0.9142 = 365.68 EUR"), approximate. The markets of the euro area (Paris, Xetra, Frankfurt, Amsterdam...) are at the top of the list and on a coloured background. Yahoo gives at most seven answers: for an American share, if you prefer a price directly in euros and no euro market appears, search for the full name ("Tesla Inc") or the German symbol ("TL0", Xetra market). You can also write the symbol by hand, or leave it empty ("none"): the security is then entered by hand.

For an ISIN, Yahoo often gives only the main market of the security (Tesla: the NASDAQ, in dollars). The search by ISIN is therefore followed by a search by the name of the security, whose markets are listed under "By the name": that is where the markets in euros are often found (Xetra, for example). An ISIN that you search also fills the "ISIN code" field if it is empty.

A chosen market offers "Keep this price": the price read (converted into euros if necessary) is saved at its date, like an online price, without going through "Refresh all the prices".

"Add to Markets" adds the selected symbol to the watchlist of the Markets tab; the button is greyed out if it is already there or if there is no symbol.

The "Saved prices" list on the sheet gives the source of each price: Entered (by hand), Online (read on Yahoo) or Money (taken from Money). The price of a purchase or a sale does not appear there: it is corrected on the movement.

A bond quoted as a percentage of the nominal value (103.85 for 103.85%) is marked by ticking "Listed in % of the nominal value": the price read online is then divided by 100 (1.0385 per unit), as is a price of 10 or more entered by hand, in a statement, or as the price of a purchase or a sale. The "Count" of such a bond is the nominal value held: 1,000 at 103.85 cost 1,038.50 €. Purchases and sales already saved keep their amount, even if you edit them without touching their price.

### Valuation

The "Valuation" view of an account follows the portfolio manager of Money, at the chosen date:

| Column | Calculation |
| --- | --- |
| Amount invested | average cost of the units held, fees included |
| Value | units x last price |
| Income | dividends and interest received for this security |
| Gain on price | value - amount invested |
| Gain | gain on price + income |
| Total return | (value + sales + income - purchases) / purchases |
| Annual ret. | internal rate of return of all the dated movements, in years of 365 days |

Fees paid in cash and attached to a security (a fee transaction that names it) reduce the result but do not count as money invested: 1,000 € bought, 50 € of fees and a value of 1,000 € give -5%.

The annual return stays empty for less than one year of history: annualising a few weeks would give absurd rates. An empty cell also marks an unknown cost (statement without cost): hover over it for the reason. The total is then marked "partial": it counts only the securities whose cost is known, so that its income plus its gain on price always give its gain (the income of a security of unknown cost stays visible on its row). Securities sold in full no longer have a row, but their income, their gain on price and their result stay in the account total, on a "Securities sold" row. When units of unknown cost are sold in full (or when a statement at last gives their cost), the calculation starts again from that day. Units received or taken without money (free units, fees in units) do not count as a purchase: they show in the value. The percentages stay readable in privacy mode.

### Returns

The "Returns" view gives the change in the price of each security over one week, 4 weeks, 3 months, the current year, 1 year and 3 years, then the total return and the annual return. The starting price of a period is the last price known before it begins, however old it is (like Money): a security whose price you update every 15 days therefore does have a rate over the week. A period stays empty only when the security has no price before it begins. For the account total, a period compares the value of the securities held at the chosen date, at the starting price and at the ending price.

### Group by kind

The "Group by kind" box, in the bar of the "Securities", "Valuation" and "Returns" views, sorts the securities by kind: shares, ETFs, funds, bonds, euro funds, then "Other". Each kind starts with a greyed row with its name, its number of securities and its subtotal; its securities follow, indented; the account total stays at the bottom.

| View | Subtotal of each kind |
| --- | --- |
| Securities | value and gain (the value follows what you type, preceded by "about") |
| Valuation | amount invested, value, income, gain on price, gain, total return and annual return |
| Returns | value, change over each period, total return and annual return |

The returns of a kind are computed on its securities alone, like those of the total: the annual return is the internal rate of return of their movements, not an average of the rows. A kind that has a security of unknown cost is marked "partial". Securities sold in full stay on the "Securities sold" row, outside the kinds.

The choice is kept by the browser and applies to all accounts. Untick the box to go back to the list by name.

The kind of a security is chosen when it is created and can be corrected in its sheet (click its name), field "Kind". A security taken from Money is classed as "Share" if it is one for Money, "Other" otherwise: an ETF or a fund taken from Money needs to be reclassified in its sheet to join its kind.

### Purchase, sale, income

In an account, the buttons at the top open a window that shows the effect on the cash:

| Button | Number of securities | Cash |
| --- | --- | --- |
| Purchase | goes up | goes down by the price and the fees |
| Sale | goes down | goes up by the price, less the fees |
| Income | does not change | goes up (dividend, interest) |

A purchase or a sale is neither an expense nor income: it does not appear in the reports. An income is an ordinary transaction, with its category. A switch between funds is recorded as a sale and a purchase. Payments in and fees taken in cash are entered in Transactions.

### Correct or delete

- "History" view: the pencil corrects a purchase, a sale or a statement, the bin deletes it. A correction that would make a sale impossible is refused.
- "Cash" view: the pencil and the bin correct an income; "Open in Transactions" shows all the transactions.
- Name of a security: opens its sheet, with its saved prices, which you can delete one by one.

An account whose securities are tracked is not reconciled: its purchases and sales have no transaction to tick.

### Changes

The "Changes" view lists what has made the value of your securities rise or fall. It exists for one account (next to "History") and for all accounts ("Changes" button on the home page). These are the same amounts as the "Gains on securities" and "Losses on securities" rows of the Reports tab (see [Pivot table](#pivot-table)). Nothing is entered: everything is recalculated from your prices and your movements, so a corrected price also corrects the view.

Choose the "Period" (the same as in Reports, plus "All" and "Custom range") and, if necessary, a security. Each row gives:

| Column | Meaning |
| --- | --- |
| Cause | Price (new price), Purchase, Sale or Statement; "Purchase + price" or "Sale + price" when a price was also saved that day |
| Old price, Price | the price before and after, with their date |
| Change | the difference between the two prices, in % |
| Effect | the gain (in green) or the loss (in red), in euros; when you hover over a purchase, a sale or a statement, its detail |

The foot of the table gives the total of the gains, of the losses and the balance of the period.

- A new price is worth number of units x (new price - old price).
- The fees of a purchase or a sale count as a loss; a sale counts the difference between its price and the last known price.
- The view gives one row per security and per day. A purchase (or a sale) and a price saved the same day, entered or read online, therefore fit in a single row, "Purchase + price": the new price is not forgotten, it is counted in this row. Leave the mouse on its effect for the detail: "Units already held" (their rise or fall since the old price), "Units bought" or "Units sold" (the difference between the price of the day and the price of the movement) and "Fees". The three add up to give the effect. Example: 10 units held at 100, 6 bought at 109 with 2 of fees on the day the price moves to 110, that is +100 + 6 - 2 = +104.
- A statement that starts from zero (starting position, import from Money, security added) does not count: only the later changes count. A statement that changes a number already held counts the value added or removed, less the payment it declares (total cost). Entering or correcting only the total cost, without changing the number, does not count. This is how a euro fund or a PEE (company savings plan) updated by statement shows its interest or its employer matching.
- A month without a new price has no row for that security: the change falls in the month when the price is saved.
- Units moved from one account to another by two statements give a loss in the account that loses them, nothing in the one that receives them if it had none.

"To check" marks a price that has changed by more than 20%: often a typing error. Without a previous price, the price is compared with the average cost of a unit. The pencil (or the name of the security) opens its sheet, where the price can be corrected or deleted; it is greyed out when the price comes from a purchase or a sale of another account, which is corrected on that movement. On a purchase, sale or statement row, the history icon opens the movement in "History"; on a "Purchase + price" or "Sale + price" row, a pencil also opens the sheet of the security, to correct the price of the day. The amounts are blurred in privacy mode; the percentages stay readable.

#### Security added without a price: the first price does not count

A security added with a number of units and a total cost, but without a price, is worth its cost as long as no price is known. Its first price counts neither as a gain nor as a loss: like a starting statement, it sets the value, and only the later changes count. The difference from the cost can be seen in the "Valuation" view (gain on price), not in a month of the reports.

| Date | What you do | Value used | Gains of the month |
| --- | --- | --- | --- |
| 10 January | "Add a security": 100 units, total cost 5,000 €, price left empty | 5,000 € (the cost) | 0 € |
| February to April | nothing | 5,000 € | 0 € |
| 15 May | you enter the price: 80 € | 100 x 80 = 8,000 € | 0 € |
| 20 June | new price: 82 € | 8,200 € | +200 € |

One exception: if this first price is the price of a sale of these units, the sale keeps its result (price less cost). Selling the 100 units at 80 € on 15 May counts +3,000 € that month. The same rule applies to a security added without cost or price.

## Loans tab

The "Loans" tab follows your loans (property, consumer, vehicle): the capital still owed, the interest paid and remaining, the percentage repaid and the end date, instalment by instalment. It carries the **beta** badge: the feature is experimental, and its calculations and screen may still change. Check the figures against those of your bank and report any difference.

The principle: each loan has an account of type **Loan** (availability **Debts**), whose negative balance is the capital still owed. The monthly payment taken from your bank account becomes a transfer to this account: the capital part is no longer an expense (it is savings), only the interest and the insurance are. The loan therefore acts everywhere: net worth, reports, savings, Sankey.

The home page lists your loans: still owed, share (insured share), percentage repaid, interest paid and remaining, month of the last instalment and number of failed checks. The percentage repaid comes with a bar that fills as the instalments go by. Click a column title to sort the list (a second click reverses the order; amounts, percentages and dates start with the largest or the most recent). Click a name to open its sheet.

### Create a loan

Click "New loan" and copy your contract:

| Field | What it is for |
| --- | --- |
| Name, Institution | The name of the Loan account created with the sheet, and the bank. |
| Account the payments leave from | The account the monthly payments leave from; it limits the search for the payments to link. Create it first in the Accounts tab if it is missing. |
| Type | Property, Consumer, Vehicle or Other. |
| Capital borrowed, Nominal annual rate | The contract rate without insurance (3.445 for 3.445%), not the APR. The APR is noted separately, for the record. |
| First instalment, Number of instalments | The date of the first payment and the term in months (600 at most, that is 50 years). The following instalments fall on the same day of the month (the last day for a shorter month). |
| Monthly payment without insurance | Filled in by the calculation as soon as capital, rate and term are entered. If the contract gives another figure (rounding by the bank), keep that of the contract: the difference is pointed out below the form. |
| Insurance per month | The borrower's insurance, fixed, on top of the monthly payment. |
| Insured share (%) | Your share of the loan: 100 if you carry it alone, 50 for a loan held by two people (see below). |
| Starting point | "Since the beginning" or "Along the way", with the date and the capital still owed known on that date. |
| Tracked separately | Proposed to match the account the payments leave from; see [Account tracked separately](#account-tracked-separately). |

"Since the beginning" follows the loan from its first instalment: past payments can be linked, which removes them from the expenses of past years (the reports become correct). "Along the way" starts from a known capital still owed: only the following instalments count, older payments remain expenses.

The Loan account is created with the sheet and appears in the Accounts tab. Its sheet is edited here, with "Edit": changing the capital, the rate or the term of a calculated loan recalculates its whole schedule.

### The sheet of a loan

- At the top, what is still owed, your share when the insured share is not 100%, the interest paid and remaining and the total cost (interest and insurance), then a bar that shows the part of the capital repaid and the next instalment.
- The **checks** (see below).
- The "Search for the payments", "Adjust" and "Take over the schedule of the bank" buttons.
- The characteristics of the loan.
- The **repayment schedule**: for each instalment the monthly payment, the capital, the interest, the insurance and the capital still owed. A past instalment is marked "Paid", "Missing", "Difference", "Missing statement" or "Paid elsewhere" (see below); the next one is highlighted.

For each instalment that has fallen due, NovaCompte itself writes an interest transaction in the Loan account (category "Intérêts d'emprunt", loan interest) and, if there is insurance, an insurance transaction (category "Assurance emprunteur", borrower's insurance), under the parent "Crédits" (loans). These transactions are rewritten from the schedule at each change to the loan and once a day, at the first display of a balance (dashboard, Accounts, Reports, Loans or Claude): an instalment that has fallen due counts everywhere without opening the Loans tab. Editing them by hand is pointless: the change is undone at the next synchronisation.

When the capital still owed reaches zero, the sheet offers "Close the account": an ordinary closure (see [Closed account](#closed-account)).

"Delete" erases the loan, its Loan account, its schedule and the transactions written by NovaCompte. The linked payments become ordinary transactions again, without a category. This is refused as long as a rule or an import still targets the account.

### Search for the payments

"Search for the payments" examines all the instalments of the loan that have fallen due and looks, in **all your accounts**, for the debits that could pay them. The account the payments leave from may have changed during the loan: each transaction offered shows its account and its category. The window has two parts.

- **Before the tracking starts**: a loan created "Along the way" is followed only from its starting date. The monthly payments made before remain ordinary transactions, often filed in a transfer category (for example "Mouvements de dettes > Capital remboursé" (debt movements > capital repaid) after an import from Money): they then appear in no report. This part finds them. Instalments older than your first transaction in NovaCompte are not examined.
- **Since the tracking started**: the instalments without a payment, then, folded, those already linked.

Each instalment has a status:

- **found**: a debit of the exact amount (monthly payment plus insurance, to the cent), at most 7 days from the instalment, with the usual description of the loan. A single debit found for its instalment is already chosen. These instalments are folded under a line that says how many will be linked, account by account ("24 instalments found, all to link").
- **doubtful**: a debit that does not meet all these conditions. The reason is shown: "amount" (at most 10% off), "date" (at most 20 days off) or "description" (exact amount, but unknown description). It is never chosen in advance.
- **missing**: nothing found. "Pick a transaction" lists the debits of any amount within 45 days of the instalment: choose the right one. Otherwise, two choices:
  - **"Missing statement"**: the statement of that month is not in NovaCompte. Nothing proves the payment: the instalment is never marked "Paid", it remains **to be found**, and the sheet of the loan reminds you of it. On the day you import the statement, "Search for the payments" offers the real payment, which takes its place.
  - **"Paid elsewhere"**: you know that the instalment was paid, from an account that is not in NovaCompte (old account, a relative's account).

  In both cases, NovaCompte writes a transaction on the Loan account: the debt goes down as the schedule plans, none of your accounts moves and the instalment counts in no report.

NovaCompte learns the **usual description** of the loan by itself: that of the payments already linked, and that which pays the exact amount of at least three instalments (there may be several, if the bank has changed). The numbers in the description are ignored. As soon as a description is known, a purchase of a similar amount is no longer offered.

The instalments that await a choice from you always stay visible. Those before the first known payment, with no transaction at all, are folded separately.

Only one transaction per instalment, and a transaction is offered for only one instalment.

**Changing dates.** If several instalments in a row are paid with the same delay (the bank has changed the payment day), a line groups them: "From instalment 12, the payments arrive 8 days after the planned date". "Accept all" chooses them all. A payment that you have chosen no longer triggers the "Date" check. If nothing was taken for one month between two paid instalments, the window suggests a **deferral** of an instalment: then take over the repayment schedule of the bank, which carries the new dates ("Take over the schedule of the bank" button), and run the search again.

**The starting date moves back.** When you make a choice for each instalment before the start of the tracking, without a gap, the tracking starts again earlier. The window shows "The tracking will start at instalment N" and updates it at each choice. An instalment left without a choice stops the takeover: the tracking goes month by month, without skipping any, and the older instalments stay **waiting**, even if found. A box at the top of the window then names the missing months ("3 months are missing: October 2021, November 2021, June 2022"), with a button to mark them all "Missing statement"; "Confirm" asks for confirmation before leaving instalments waiting. If you have the statement, import it instead, then run the search again. The repayment schedule does not change. The Loan account opens earlier, with the capital still owed of the schedule. At the old starting date, any difference from the bank's figure entered at creation is written as a "Recalage" (adjustment). The interest and insurance of the instalments taken over then appear in past reports, and the "Loan capital repaid" option (Reports tab) counts these monthly payments.

"Confirm" applies everything at once. NovaCompte first makes a **backup** of the database (named "avant rattachement credit" (before linking the loan) followed by the name of the loan, see [Backup and restore](#backup-and-restore)). Each chosen debit then becomes a transfer to the Loan account: it leaves the expenses and its category is set aside. The amount and the date of the bank transaction never change.

**Undo.** "Unlink" undoes a link, one at a time, in the window (instalments already linked) or in the checks: the debit becomes an ordinary transaction again and gets back the category it had before (a debit linked before this version stays without a category). "Cancel" removes an instalment marked "Missing statement" or "Paid elsewhere". The starting date does not move: the instalment is missing again. To cancel a big mistake in one go, restore the backup.

For the following months, a transfer rule to the Loan account (Rules tab) links the next payments at import. Claude can suggest it. A debit sent to a Loan account, by a rule, in the preview of an import or by hand in the Transactions tab, immediately creates its opposite transaction there: the Loan account is never imported, there is no other side to wait for, and the debt goes down straight away. A transfer to the Loan account that remained "waiting" (made before this version) is offered in "Search for the payments": linking it creates its opposite transaction.

### Checks

The checks compare the schedule and the linked payments, without correcting anything:

- "Missing": an instalment that has fallen due with no linked payment;
- "Amount": a payment different from the monthly payment plus the insurance (the difference is shown);
- "Date": a payment more than 7 days from its instalment;
- "Balance": the balance of the Loan account differs from the capital still owed of the schedule at the last instalment that fell due, or from the figure of an adjustment dated after it.

The "Unlink" button of a payment with a difference undoes its link: the debit becomes an ordinary transaction again, with the category it had before it was linked (the backup made before linking lets you get everything back). A payment that you have picked yourself, in "Search for the payments", does not trigger the "Date" check.

### Adjust

Your bank shows a capital still owed on a date (annual statement, online account): "Adjust" aligns the loan with this figure. NovaCompte writes the difference in the Loan account, a "Recalage" (adjustment) transaction dated that day, so that the balance equals the bank's figure. For a calculated schedule, the sheet immediately shows this figure as what is still owed, until the next instalment (zero after a full early repayment).

- For a calculated schedule, the following instalments are recalculated from this capital, with the same monthly payment: after an early repayment, the term gets shorter. The adjustment is kept: if you then change the loan (the insurance, for example), the recalculated schedule starts again from this figure on this date and the early repayment is not lost. The sheet shows the last adjustment; the "Term of the contract" remains that of the contract, and the real last instalment is given at the top of the sheet.
- For a schedule taken over from the bank, nothing is recalculated: a difference of more than one euro is refused; in that case take over the new schedule of the bank. An accepted difference (one euro at most) does not trigger the "Balance" check.

The last figure entered is the right one. An adjustment dated before an adjustment already made replaces it: the more recent "Recalage" transaction is removed, so that the same difference is not corrected twice.

The date of the bank's figure can be neither in the future nor before the opening of the Loan account (the starting point of the loan). Taking over the schedule of the bank erases the last adjustment: the bank's schedule already contains what has happened.

### Take over the schedule of the bank

The calculated schedule may differ from the bank's by a few cents (rounding), and it knows neither pre-repayment interest nor payment steps. If you have the bank's repayment schedule, copy it from Excel or a PDF and paste it into "Take over the schedule of the bank", one row per instalment: date, monthly payment without insurance, capital, interest, insurance (optional) and capital still owed, separated by tabs or semicolons. A row of titles at the top is ignored. Claude can also read the schedule in a PDF or a screenshot and take it over for you.

Each row is checked (no negative amount, capital plus interest equal to the monthly payment, capital still owed that follows on, increasing dates, and a positive borrowed capital on the first row); an inconsistency is refused with the number of the faulty row. The schedule taken over replaces the old one and is the reference: its terms (rate, term, monthly payment) can only be changed by taking over a new schedule.

### Insured share and tracking separately

- The **insured share** affects only net worth: a loan at 50% counts for half of its balance in the net worth of the dashboard and the reports. The Loan account keeps the total capital still owed (Accounts and Loans tabs), and the interest, the insurance and the monthly payments are still counted in full.
- **Tracked separately** is that of the Loan account: a loan tracked separately (the loan of the joint account) leaves net worth and savings like any [account tracked separately](#account-tracked-separately).

### Limits of the beta

- No variable rate, deferred repayment, adjustable instalments or stepped loans entered as settings: in these cases take over the schedule of the bank, which is never recalculated.
- An early repayment keeps the monthly payment (the term gets shorter); if the bank has lowered the monthly payment, take over its new schedule.
- The insured share applies to the debt alone, without the value of the property: a property loan at 50% brings half of the debt into net worth while the house is not yet in it.
- A loan counted in net worth but paid from an account tracked separately (the joint account) brings capital into your net worth without any income to match: the capital repaid by the joint account. No special treatment in the beta; choose loan by loan.
- The checks do not show up in the "To do" alert of the dashboard.
- Importing a Money file does not create a loan.

## Subscriptions tab

The "Subscriptions" tab answers three questions: how much your regular payments cost over a year, which have gone up, and which are stopping or continuing when they should not. NovaCompte finds them in your transactions; you decide which to follow. The tab never changes a transaction.

### The regular payments found

The "To sort" tab lists the expenses that come back at the same pace: every week, every month, every 2 months, every quarter, every 6 months or every year. Two kinds of payments are recognised:

- payments **at the same price**: a film platform, an insurance, a phone plan. A change of price does not break the series, it is noted as an increase or a decrease;
- **bills whose amount changes** every time: energy, water, school canteen. The price shown is then an average of the last year, written "approx.".

In general three payments at the same pace are needed; two are enough for a yearly payment, six are required for a weekly payment. Transfers between your accounts and the rows produced by the Loans tab are not counted.

Two lines may have the same name, the same price and the same date: the account is then written after the name. A bank, for example, takes the same account fee on each of your accounts. These are two payments: each line is followed, dismissed and renamed without touching the other. In one account, two equal payments are told apart by their date: a phone plan taken on the 5th, another on the 19th. Taken on the same day from the same account, they are added up.

1. Click a row to see on the right the transactions found and their curve.
2. Click "Follow" to keep it, or "Dismiss" so that it is no longer offered. The next payment takes its place: you can sort the whole list without leaving the panel.
3. If the name means nothing to you, click "Edit...": give your own, add a note if needed, then click "Follow".
4. "Follow all" keeps the whole list at once. "Dismiss all" dismisses it, after a question: the payments move to the "Dismissed" tab.

The type offered can be changed in the detail, before you click "Follow": see [Choose or add a type](#choose-or-add-a-type).

A shop you go to often may be offered by mistake: dismiss it.

### The payments followed

At the top, a sentence gives the cost of the payments followed: per month on average, then per year. Amounts in different currencies are never added together: each currency has its own row.

Below, the screen has two parts: the list on the left, the detail on the right. Four tabs choose the list; an empty tab is not shown.

| Tab | What it holds |
| --- | --- |
| Followed | The payments you follow |
| To sort | Those NovaCompte found, waiting for your choice |
| Cancelled | Those you have stopped |
| Dismissed | Those you do not want to follow |

The list of the payments followed gives for each one:

| Column | What it says |
| --- | --- |
| Name | Your name, then your note; the account, if two payments have the same name; the label of the last transaction is shown when the mouse is on the name |
| No. | The number of payments found, over five years at most; the mouse over it gives the date of the first |
| Price | The last price paid and its pace, or the average of the last year for a bill ("approx."); an increase of less than a year is written before it |
| Per year | The price brought to one year |
| Next | The expected date of the next payment, or "Late" (payment expected, not seen), "Stopped?" (several payments missed), "No payment" |

Above it, buttons show a single type of payment: subscriptions, bills, insurance...

"Late" is shown only if the account has transactions more recent than the expected date: a statement not yet imported is not a missed payment.

### The detail of a payment

Click a row: the panel on the right shows this payment, and the row stays marked. You find there its price, its last price change, its type, its category, its account, the number of payments and the date of the next one, then its curve, the buttons to act and its last transactions. "See the ... payments" shows them all.

The cross closes the detail. The panel then shows the total followed and its share by type: subscriptions, bills, insurance, loans, your types.

On a small screen, the detail takes the place of the list; "Back to the list" returns to it.

### See and compare the curves

The curve of the panel is the one of the payment chosen, followed or not. With no payment chosen, it is the total of the followed payments. Cancelled payments count in it until their last payment, otherwise the past would look cheaper than it was.

To compare several followed payments:

1. Click "Compare", above the panel: a box appears before each name.
2. Click the rows you want. Sixteen curves at most are shown together; from the ninth on, the colours come back, dashed.
3. "Untick all" goes back to the total. Click "Compare" again to return to the detail; your boxes are kept.

Choose the period above the curve: 1 year, 3 years, 5 years, or "Dates" to give your own. The curve counts whole months and goes back five years at most.

| Choice | For one payment | For the total |
|---|---|---|
| Per month | Its price brought back to a month: €60 a year counts for €5 | The monthly cost of all the payments |
| Price paid | The last price paid, as it is | The sum really paid each month |

"Per month" lets you compare a yearly payment and a monthly one. A bill whose amount changes counts for its amount of the month: the end of the curve can thus differ a little from the average written at the top of the tab. A payment has no curve before its first known transaction: the total of the oldest months can be incomplete.

Amounts in two currencies are never added up: the total keeps the main currency and says which one it leaves out.

NovaCompte remembers the period, the choice of amounts and the ticked boxes.

### Sort, choose the columns, tighten the rows

- Click the title of a column to sort the list; click again to reverse the order. A small arrow shows the column of the sort.
- The "Columns" button, above the detail, chooses which ones to show in "Followed" and in "To sort". You can add "Category", "Account", "Type", "Pace", "Per month", "Change", "Last", "Status", "Description" and "Note", which the detail gives too. "Default columns" goes back to the first choice.
- "Tight rows", at the top of the same menu, keeps each payment on one line. A text that is cut is shown whole when the mouse is on it. Untick it for airier rows.

NovaCompte remembers these choices, list by list.

### Choose or add a type

The type is a list, in the detail of a payment and in the "Type" column if you show it: click it to change it. NovaCompte knows Subscription, Bill, Insurance, Loan and Other.

To add your own, choose "New type...", give its name (for example "Donations" or "School"), then save. It is then offered for every payment, with its total and its filter. A type that no payment has any more goes away from the list.

A loan already followed in the [Loans tab](#loans-tab) does not appear here if its payments are linked to it: it would be counted twice.

### Match the transactions of a payment

A bank sometimes changes the label of a direct debit, and the same payment does not always have the same name depending on how it is imported. NovaCompte recognises most of these changes by itself. When it cannot, the payment turns "Late" although it was taken. If transactions of the same price went through on the expected dates, the detail then shows "1 similar transaction": click it.

This window also opens with the "Match..." button of the detail:

- **Link a transaction**: the transactions that look like the payment are offered, the most likely first. You can also search for one by name. Click "Link".
- **Names recognised**: the name of a linked transaction is remembered, and the next payments under this name are recognised by themselves. The cross forgets a name, with the transactions linked under it.
- **Transactions of this payment**: "Unlink" takes out one that should not be there. It will not come back by itself.
- **Transactions unlinked**: "Put back" returns one to the payment.

A transaction belongs to one payment only: linking it here takes it out of the other. Matching never changes the transaction itself.

If a payment offered is in fact one you already follow under another label, the same button of its detail lets you choose which: all its transactions are linked to it.

### Edit, cancel, stop following

Click the row of a followed payment, then "Edit...". You can change its name, its type, its pace and write a note (an end of commitment date, for example). The name and the note are shown in the list; they change neither your transactions nor the recognition of the next payments.

- **"Cancelled..."** asks for the cancellation date. NovaCompte cancels nothing for you: do it with the supplier. The payment leaves the totals and moves to the "Cancelled" tab. If a payment still goes through after this date, an alert warns you.
- **"Stop following"** forgets your choice: the payment is offered again if it is still regular.
- The "Cancelled" and "Dismissed" tabs have a "Follow again" button.

### The alerts

Three alerts appear at the top of the tab and in the "To do" block of the dashboard: a price has gone up (in the last 100 days), an expected payment has not come, a payment went through after a cancellation. "See" shows the payment; "Seen" erases the alert; a new increase creates another. The alerts quote no amount: they stay readable when the amounts are hidden.

### Add a payment by hand

NovaCompte cannot guess a yearly subscription paid only once. Click "Add a payment", search for one of its transactions by name, choose it, give its pace, then click "Follow". The following payments will be linked by themselves.

### Choose the accounts

The lists at the top of the tab filter the payments by account and by person. A payment belongs to the account that paid it last. The totals and the alerts of the tab follow this choice, which NovaCompte remembers.

[Accounts tracked separately](#account-tracked-separately) (joint account, a child's account) are left out at first. Choose "With" or "Only" in "Accounts tracked separately" to see them. A ticked account or person is always shown.

When followed payments are on other accounts, a line under the list says how many. "Show all accounts" shows them.

## Markets tab

The "Markets" tab lets you follow securities (shares, ETFs, indices, cryptocurrencies) and look at their lines, as in a stock market app. It is a watchlist: it has no link with your accounts, your transactions or your net worth, and you enter neither a quantity nor a purchase price.

### Add, arrange and remove a security

1. Type at least two letters of the name or the symbol in "Add: name or symbol" (for example "air liquide", "CAC 40" or "bitcoin").
2. Click the security you want in the list that opens. The same company may be listed on several markets: the market is shown below the name (Paris, XETRA...).

Each row shows the name, the symbol and the market, a small line, the last price and the change (green if it rises, red if it falls). The arrows of the row move it up or down; the bin removes it from the list.

The "Sparklines" buttons, below the search, choose the period of these small lines for the whole list: "1D" (the day, default choice), "1W", "1M", "6M", "1Y", "5Y" or "Max". The change on each row follows the same period: that of the day on "1D", since the start of the period otherwise (hover over it for a reminder). This choice is independent of the period of the large line and it is kept for your next visits.

### Lines and periods

Click a security to show its line on the right. The "1D", "1W", "1M", "6M", "1Y", "5Y" and "Max" buttons choose the period: one day, one week, one month, six months, one year, five years or the whole history. The line is green if the security has risen over the period, red if it has fallen, and the change over the period is shown next to the price. Hover over the line to read the price on a date. Below the line: open, high and low of the day, high and low over one year, currency. The chosen period is kept for your next visits.

### Where the prices come from

The prices come from Yahoo Finance. They are delayed (by a few minutes to a quarter of an hour depending on the market) and updated when you open the tab or click "Refresh"; during loading, the top of the tab shows "Loading the prices..." and the button stays greyed out. NovaCompte keeps them for a few minutes so as not to ask Yahoo again at each click: the time shown afterwards ("Updated at ...") is the time when Yahoo was really read, not that of the click.

NovaCompte goes on the internet in three places only: the prices (this tab and the Investments tab), the bank connection if you have set it up, and the search for a new version (when you click, or once a day if you agreed to be told). For the prices, the requests leave from your computer, for your personal use. Only the symbols you follow and the text you search for are sent to Yahoo: never your accounts, your amounts or your personal data. The list of followed securities is saved in your encrypted database, with your backups.

Without a connection, or if Yahoo does not answer, the tab shows "Prices unavailable: no connection, or Yahoo cannot be reached." Your list is not lost: click "Refresh" once the connection is back (NovaCompte waits one minute before asking Yahoo again for a price that did not answer). A security that Yahoo no longer knows (delisted company, changed symbol) shows a hyphen instead of the price, without this message: remove it from the list.

If Claude is connected, it can read this list and its prices with the `list_watchlist` tool (read only). Privacy mode does not hide the prices: they are not personal data.

## Import tab

To add the transactions of a bank statement or of your Money history.

Transactions can also come directly from the bank, without a file: see [Bank connection](#bank-connection). The "From the bank" block then appears at the top of the tab.

```mermaid
flowchart LR
    A[Choose the account and the file] --> B[Analyse]
    B --> C{Preview correct?}
    C -- yes --> D[Import]
    C -- no --> A
    D --> E[Transactions tab: check the uncategorised transactions]
    E --> F[Confirm Claude's suggestions, if connected]
```

1. Choose the account that receives the transactions.
2. Choose the file: `.ofx`, `.qif` or `.csv`.
3. Click "Analyse". Nothing is saved yet. The preview shows the number of transactions, of new ones, of **duplicates**, of uncategorised transactions and of transfers, then each row with its status:
   - "New": will be imported;
   - "Duplicate": already present, will be ignored;
   - "Probable duplicate": looks like a transaction already present (same amount, date within 3 days, similar or truncated description), which is shown below the status ("Already there: ..."). It will be ignored, unless you tick "Import anyway". A warning above the preview gives their number;
   - "Transfer already entered": a transfer whose opposite transaction was created earlier in NovaCompte ("Create the opposite transaction"), shown below the status ("Replaces: ..."). Same amount, date within 3 days (15 for a Card account), whatever the description. The row of the statement takes its place: the transaction keeps its link with the other account and receives the date and description of the bank, so that it is not counted twice. Tick "Import separately" if it is not the same transfer: the row is then imported as a new transaction;
   - "Uncategorised": will be imported without a category;
   - "Transfer": transfer to another account;
   - "Split": transaction spread over several categories.
   When the file contains duplicates, the "Hide duplicates" box, at the top right of the preview, removes them from the list to leave only the rows to look at. Probable duplicates stay shown, since they await your choice, and the counters do not change. The choice is remembered for the following imports.
   The "Category" column shows the category that the row will receive (from a rule, the description memory or the classifier), or "Transfer: <compte>" for a transfer rule; "(no category)" for a row that will stay without a category.
   You can change it before importing: click in the cell and type part of the name to filter the list ("bou" finds "Alimentation > Boulangerie" (food > bakery)), or choose "(no category)". The "Transfers" group, at the top of the list, offers "Transfer: <compte>" for each open account other than the one imported ("tra" finds it): the row becomes a transfer, linked to the opposite transaction if the other account already has it, otherwise waiting until the import of the other account, as in the Transactions tab. The status changes from "Uncategorised" to "New" when you give a category, to "Transfer" for a transfer. A category chosen here counts as a choice made by hand: the description memory remembers it for the next imports.
   The "Note" column takes the note from the file (M field of a QIF; empty for an OFX) and can be edited in the same way. Exact duplicates, never imported, cannot be edited.
   For an OFX file, or a CSV whose balance is verified, the balance given by the bank is shown: compare it with the balance of the account.
   The "Cancel" button, next to "Import", abandons the analysis without saving anything and empties the preview, for example when all the rows are duplicates and "Import" stays greyed out. The copy of the file that NovaCompte kept for the import is then erased. An analysis left unfinished without "Cancel" (screen left, window closed) is erased by itself after 24 hours.
   The dates of a QIF file are read day first (DD/MM/YYYY, like French banks and Money) or month first (MM/DD/YYYY, American style): the whole file decides. A year written with two digits is read in the 2000s as long as it does not exceed the current year by more than 10 years; beyond that it is read in the 1900s ("99" gives 1999). A file of more than 10 MB is refused. A date whose first number is over 12 (25/04) proves day first, a date whose second is over 12 (04/25) proves month first. A file read month first says so above the preview. If no date settles it (all days are 12 or less, for example a statement from the 1st to the 10th of the month), the dates are read day first and a warning asks you to check them in the preview before importing.
   If the file cannot be read (a date of unknown form, an impossible date such as 31/02, or dates of both formats mixed), a "Fichier illisible" (unreadable file) message explains it and nothing is imported.
4. Click "Import (N)", N being the number of transactions that will be written. A backup is made just before.
5. The "Import finished." message offers "See the N imported transactions": the Transactions tab opens on the account, limited to the transactions that this import has just added. An "Import: N transactions" tag reminds you of this in the filter bar; its cross (or the choice of another account) brings back the full list.

You can import again a statement that overlaps the previous one: transactions already present are recognised and ignored.

### Which files

- **OFX**: the most reliable format from banks. Each transaction has a unique identifier, which rules out duplicates for certain. The memo of a line (`MEMO` field), when the bank sets one, becomes the memo of the transaction. Files in UTF-8 or Windows encoding, in OFX 1 or OFX 2 (XML) format, are read, with amounts using a comma or a point.
- **QIF from the bank**: no unique identifier; duplicates are recognised by date, amount and description. The description of the same transaction varies from one export to another (cut at 32 characters, "VIR VIREMENT COMPTE COMMUN" then "VIR Compte commun"), so NovaCompte also reports probable duplicates, see above. Amounts are read with a decimal comma, French style (`-139,20`, `1 234,56`), as well as with a point (`-139.20`, or `-1,234.56` in a Money export). Two identical transactions on the same day count as two: if the database has only one, the second is imported.

- **CSV from the bank**: the format that all banks offer. NovaCompte recognises the columns and checks them against the balance, see [CSV file](#csv-file).

For bank statements (OFX, QIF and CSV), NovaCompte assigns the category automatically: first by the [rules](#rules-tab), then from your past choices for the same payee, and finally by the [classifier](#classifier), which applies or suggests according to its thresholds. The other transactions stay uncategorised.
- **QIF exported from Microsoft Money**: recognised automatically. Money's categories, splits and transfers are brought over. The categories must exist with the same name in NovaCompte (for example after "Import the default categories").
- **Complete Money file (.mny)**: brought over directly by the "Import from Microsoft Money" card of this tab, with its password. A complete import brings all the content of Money (accounts, categories, payees, transactions, splits, transfers, ticking, securities) into a new data folder: see [Bring over your Microsoft Money history](#bring-over-your-microsoft-money-history).

An OFX or QIF file must hold only one account: a file with several accounts, a QIF of securities or a file in another format is refused with a message, and nothing is saved. An Excel workbook (`.xlsx`) is refused too: save it from Excel in the "CSV UTF-8" format.

### CSV file

All banks offer a CSV export, but each in its own way. NovaCompte finds the columns by itself: the date, the description, the amount (in one column, in debit and credit, or without a sign with a column that says D or C), the balance and the comment. It reads files separated by semicolons, commas or tabs, with or without a title row, and ignores the information lines that the bank writes above or below the table.

**Checking against the balance.** When the file gives the balance of the account, NovaCompte redoes the calculation: each balance must be the previous one plus the transaction. If everything adds up, a green "Reading verified" message shows and you can import with confidence. If the balance does not follow on a date, a message names that date: a transaction may be missing from the file.

```mermaid
flowchart LR
    A[CSV file] --> B[Columns recognised]
    B --> C{Do the balances add up?}
    C -- yes --> D[Reading verified]
    C -- no, or no balance --> E[Check the columns in the card]
    E --> F[Read the file again]
    F --> B
```

**Correcting the columns.** The "How the CSV file was read" card shows the choice made, with an example taken from each column. It is collapsed when all is well: click its title to open it.

1. Change the columns that are wrong. "Amount" can change from a single column to two columns, debit and credit.
2. Tick "Reverse the signs" if purchases appear as positive: some card statements do not write the minus sign.
3. Set "Date order" if the day and the month are swapped.
4. Click "Read the file again". The preview is rebuilt; nothing is saved yet.

Your choices are remembered after the import: the next file from the same bank is read the same way.

- **Several accounts in one file**: choose the account in "Account to import", then "Read the file again". Then import the others, one by one.
- **Unread rows**: a row that looks like a transaction, but has no readable date or amount, is listed with its number. Nothing is dropped silently.
- **Duplicates**: a CSV has no transaction identifier. Duplicates are recognised as for a QIF, by date, amount and description.
- **Bank categories**: they are not brought over. NovaCompte applies your rules and your habits.

If your bank also offers OFX, prefer it: its duplicates are recognised for certain.

### Bring over your Microsoft Money history

To leave Money while keeping all its history, NovaCompte reads your Money file (`.mny`) directly: there is no longer a separate tool or an intermediate file. You give the file and its password, NovaCompte brings over everything and shows the balance of each account so that you can compare them with those of Money.

Before you start:

- Keep your Money file (`.mny`) and its password if it has one. Close Money: your file is not changed, NovaCompte reads a copy of it.
- The import is only possible into a database **with no account and no transaction**, so that nothing is mixed with your data. If you have just installed NovaCompte, this is already the case: create no account and no transaction before the import.

**From the first launch wizard (the normal case for a newcomer).** On the first screen, tick "I come from Microsoft Money": the wizard then counts four steps instead of three. After the recovery key, the fourth step asks for your `.mny` file and its password (leave the field empty if there is none), then "Bring over my history". During the import, the activity bar at the top of the page shows "Reading the Money file...". If the file is refused (wrong password, unreadable file), the message shows in the step, the file stays chosen, the password field is cleared: type the password again, or click "Skip this step" to open NovaCompte without the import and do it later from the Import tab. When the import is done, NovaCompte opens and shows the balance of each account. If Java is not available in this installation, the step says so and a "Continue" button opens NovaCompte.

**From the Import tab.**

1. Open the **Import** tab, "Import from Microsoft Money" card.
2. Choose your Money file (`.mny`).
3. Enter the password of the Money file (nothing shows while you type; leave it empty if the file has none). The password is not written anywhere: it serves to read the file, then the field is cleared.
4. Click "Bring over my history" and wait, this can take a minute or more; the indicator at the top of the page shows that the import is working. Do not reload the page and do not open NovaCompte a second time, otherwise the new attempt answers "Another action is in progress". The whole database of this folder is replaced by the content of Money: it has no account and no transaction yet, but whatever you have already set there (people, rules, settings, Claude tokens) is lost, hence the value of doing the import first. A backup of the database is made just before.
5. The result shows the number of accounts, transactions, categories, linked transfers and uncategorised transactions, then the balance of each account. **Compare these balances with those of Money**: they must be identical.

To read the file, NovaCompte makes a temporary copy of it in the temporary folder of the computer; this copy is deleted at the end of the import, successful or not, or at the next unlocking if Windows still holds it at that moment (or if NovaCompte was stopped abruptly). Nothing else is left on the disk: you have no file to delete. One exception: after a power cut during the import, the temporary file that the web server writes for any upload can stay in this temporary folder, until the system cleans it up; it is a copy of your Money file as you gave it, not extracted data.

**If the card does not offer the form.**

- It explains that the import is done in a new folder: the database already holds accounts or transactions. Do not replace it this way. In the Windows application, create an account folder from **Settings**, "Account folders" card, "New folder" button (the "Go to Settings" button of the card leads there, see [Several account folders](#several-account-folders)); in the wizard that opens, tick "I come from Microsoft Money", or let it create the empty folder and do the import from the Import tab. On a server (Docker), there is only one account folder and no "Account folders" card: the card then says that a Money import requires a new installation, that is, a new data folder.
- It says that the Money import is not available in this installation: the program that reads the Money file (Java) is not part of it.

**If the import fails.** The message shows and nothing is changed: check the password, that the file really is a Money file and that Money is closed, then start again. If the connection is cut during the import (on a server, a time limit exceeded), NovaCompte checks by itself whether it succeeded: as long as it is still working, the page waits (the indicator at the top of the page stays shown), then it shows the result or asks you to check your accounts and their balances in the Accounts tab; if the database has stayed empty, it says that the import did not succeed and you can try again. If NovaCompte is still working after ten minutes, or no longer answers, the page says that the outcome is not yet known: reload it later, the card shows "A Money import is running" as long as it is not finished, then its result. In the wizard, click "Skip this step" then: the Import tab will say whether it succeeded. If the failure comes from "Windows refuses to replace the database file", another program (antivirus, synchronisation or backup of the Documents folder) is keeping the database open: NovaCompte tries again for about ten seconds, then gives up and keeps your database. Exclude the data folder from that program, or move your data out of Documents (Settings, Security, "Move my data"), then start the import again.

**Securities and investments.** The investment accounts of Money are brought over with their securities, purchases, sales, income and prices, and arrive in the [Investments](#investments-tab) tab. An investment account and its "(Liquidités)" (cash) account become a single account. Dividends and interest become income, fees become expenses; a purchase or a sale is neither. The result shows:

- for each account, its value and **whether it is identical to Money**: the value in Money is computed separately, directly from the file. In orange, the cash and the numbers of shares are identical but the value cannot be compared, for lack of a recent enough price in Money; in red, a difference to check;
- "To check": each case that the import had to decide (number of shares corrected, price adjusted, unknown activity of which only the money is brought over...);
- "Rows of the file": all the rows read are brought over, merged or left out, and those left out come with their reason.

A reinvestment of dividends or interest adds shares at their cost, with no cash movement. A stock split ("Diviser les actions" in Money) is reported in "To check" but does not change the number of shares: Money itself does not apply it to that number, nor to the value of the account. If the number of shares is wrong after a split, correct it with a statement in the Investments tab.

The securities of an account held in a currency other than the euro are not brought over, and a security in a foreign currency is counted at what it cost. The nature of a security (fund, bond, ETF) is to be completed in its record: Money does not reliably distinguish it.

The categories of Money are brought over as they are, with their splits. Once you have checked the import, continue with the **Transactions** tab to file what remains uncategorised.

### Freshness of the accounts

The "Freshness of the accounts" card, at the top of the Import tab, says which accounts are waiting for a new statement. It lists the open accounts already fed by an import, the most overdue first: date of the last transaction, age (green badge up to 7 days, orange up to 30, red beyond) and date of the last import. Clicking the name of an account chooses it as the destination account; you only have to choose the file.

Accounts never imported (kept by hand or brought over from Money) are only counted under the table: their age is in the "Last transaction" column of the Accounts tab. The card does not appear as long as no account has been imported. It updates each time the tab is opened, after an import and after an undo.

### Import history and undo

The "Import history" card lists your imports, from the most recent to the oldest: date, account, file, format, number of new transactions and number of transactions that remain. The list can be filtered by account.

NovaCompte keeps an **encrypted** copy of each imported file in the `imports` folder of your data (`<date>_<heure>_<nom>.enc`). To get the original file back: click "Open an encrypted copy", choose the `.enc` file, and NovaCompte downloads it decrypted. The downloaded file is no longer encrypted: delete it after use. Only the database that wrote a copy can open it. With NovaCompte on a server, first take the `.enc` file from the `imports` folder of the server.

To undo an import (wrong account, wrong file):

1. Click "Undo" on its line.
2. Read the summary: number of transactions deleted, including those changed since the import or already reconciled, linked transfers in other accounts that will be waiting again, splits and suggestions deleted.
3. Click "Undo the import" to confirm, or "Keep".

The Money import of an account with securities cannot be undone this way: restore the backup made before the import. A backup is made just before. The button is greyed out when no transaction of this import is left. After the undo, the other side of a transfer to another account stays a transfer waiting to the account of the undone import: import the right file again and it is linked again by itself.

## Banks tab

Beta feature. The Banks tab gathers the connection to your banks through Enable Banking: at the top, your Enable Banking application; below, one tile per connected bank, then the "+ Connect a bank" tile.

- **One tile per bank.** It shows the logo of the bank with its name below, or, without a logo, the name of the bank in large type; the state of the access ("Authorised until ..." in green, "To reconnect" in red); the number of accounts of the bank linked to a NovaCompte account ("2 accounts linked").
- **A click on a tile** shows the detail of the bank below the grid: its accounts, the NovaCompte account of each one, the date of the last fetch and the "Fetch" button, as well as "Renew" and "Disconnect". Only one bank is open at a time, its tile is framed. With a single connected bank, its detail is open straight away; a bank that has just been connected also opens by itself.
- **The logo** is downloaded once, from the Enable Banking site, at the end of the first connection of the bank, then kept in your database: showing the tab does not call the internet. If the logo could not be downloaded, the tile shows the name; the next connection tries again.

![Banks tab: two connected banks, one with its logo, the other with its name, and the detail of the first open below the grid](/static/assets/aide/connexion-bancaire/banques-tuiles.png)

### Bank connection

Beta feature: NovaCompte reads the transactions of your accounts directly from your bank, with no file to download, through Enable Banking (PSD2 access to account information, read only). It stays off as long as you have not declared your application in the Banks tab.

The setup is done once, in four stages: create your application on the Enable Banking site, declare it in NovaCompte, connect your bank, then choose the NovaCompte account for each account of the bank. After that, one click on "Fetch", in the Import tab, is enough. You need an email address and your online banking access codes.

#### What it is for

- **Fetch transactions without a file.** The "Fetch" button, in the Import tab, brings the new transactions of an account into the usual preview: duplicates reported, categories suggested by your rules, nothing is saved before "Import". The batch appears in the import history and can be undone like a file.
- **What banks give.** In principle, current accounts and cards: that is what banks open under PSD2 for account information. Livrets (savings books), PEA (French share savings plan), life insurance and loans are generally not offered: keep following them as you do today (file import, statements of the Investments tab, Loans tab).
- **Nothing is read without a click.** Neither at start-up nor when you open a tab: showing the Banks tab or the Import tab only reads the NovaCompte database, logos included. Enable Banking is only called after an action of yours: a button of the Banks tab (save the application, connect, renew, disconnect, erase everything) or "Fetch"; choosing the NovaCompte account for an account of the bank does not call it.
- **What leaves your machine.** To Enable Banking: a token signed with your key, the name of the chosen bank, its country and the return address, the return code given by the bank and, to read an account, the identifier that the bank gave that account and the start date. At the end of the connection of a bank, NovaCompte also downloads its logo from `enablebanking.com`, once only, sending nothing other than the request for the image. No account, amount, category or transaction of NovaCompte leaves.
- **What stays with you.** The private key, the connected banks, their logos and the links are stored in your encrypted database. The key is never shown again, nor written in a log. The transactions received are only written when you click "Import".
- **Free for a private person.** An application activated by linking your own accounts runs in restricted mode at Enable Banking: free for personal use, and only the accounts you have linked yourself can be read. ⚠ To add another bank, first link its accounts on the Enable Banking site (see the box in [Create your Enable Banking application](#create-your-enable-banking-application)).
- **Access limited in time.** The bank grants access for a period that it sets (180 days at Boursorama); you then have to renew it, in a few clicks (see [Renew, disconnect, erase everything](#renew-disconnect-erase-everything)).

#### Create your Enable Banking application

Each person uses their own Enable Banking application: NovaCompte has no shared key. It is created once, on the Enable Banking site (in English).

1. Register on `enablebanking.com`, then open the control panel ("Control panel") and its "API applications" section.
2. Create a new application in the "Production" environment: that is the one that gives access to your real banks.
3. For the key, choose "Generate in the browser": the browser creates the key pair and downloads the private key in a file `<identifiant de l'application>.pem` (named after the application identifier). Store this file away from shared or synchronised folders (OneDrive, Dropbox, shared folder of the NAS) and do not send it to anyone: it gives access to your accounts. NovaCompte then keeps it in its encrypted database.
4. Give the application a name, for example "My budget".
5. In "Redirect URLs", declare the address where the bank will send you back after you agree. It must start with `https`: an address in `http://localhost...` is refused with the message "uses unsupported scheme".
   - With NovaCompte installed on your PC: `https://localhost:8000/retour-banque`. This page will not display, that is expected: NovaCompte only needs its address.
   - With NovaCompte on an `https` server: the `/retour-banque` address of that server, for example `https://<nom du serveur>/retour-banque` (with your server name). The bank then brings you straight back into NovaCompte, which finishes the connection by itself (see step 5 below).
   - You can declare several (the PC and the server): NovaCompte will ask you which one to use.
6. In production, four fields are compulsory:
   - the description, for example "Personal use: reading my own accounts in my budget software";
   - your contact email address;
   - the address of a privacy policy and that of terms of use: a personal page is accepted.

   <!-- capture Enable Banking : formulaire-creation.png -->

7. Click "Register". The application appears, marked "Inactive".

   <!-- capture Enable Banking : application-inactive.png -->

8. Activate it with **"Activate by linking accounts"**, and not with "Request activation" (that request opens the paid review reserved for companies). Choose your bank: its own sign-in page opens; identify yourself and accept. Link all the accounts that NovaCompte will have to read: in restricted mode, only those can be read. To add one later, link it the same way, then renew the connection of the bank in NovaCompte.

   <!-- capture Enable Banking : comptes-lies.png -->

9. Copy the application identifier, shown on its page (it is also the name of the `.pem` file).

> ⚠ **One bank = accounts linked first on Enable Banking.** A private person's application stays in restricted access ("Restricted"): it only reads the accounts linked on the Enable Banking site. At activation, you link the accounts of a first bank. For each other bank, go back to the page of the application ([Enable Banking panel](https://enablebanking.com/cp/applications)), click "Link accounts" and sign in to that bank, **only then** connect it in NovaCompte. Without this, the connection succeeds but the bank gives no account. Do not click "Request unrestriction": unrestricted access is paid and reserved for companies.


#### Declare the application in NovaCompte

![Banks tab before setup: the form for the Enable Banking application](/static/assets/aide/connexion-bancaire/banques-vide.png)

1. Open the Banks tab, in the left bar, under Import.
2. Paste the application identifier in "Application identifier".
3. Choose the `.pem` file in "Private key (.pem file)", or paste its whole content, from the `-----BEGIN` line to the `-----END` line, in the text area.
4. Click "Check and save". NovaCompte queries Enable Banking: nothing is saved if the identifier or the key are refused, and the fields stay filled in so that you can correct them.

Once the application is accepted, the two key fields are cleared: the key does not stay in the page. The tab shows at the top the identifier and the report from Enable Banking: "Application "My budget" checked (PRODUCTION)", followed by the declared return addresses. This report shows in red, with what to do, if the application is not yet active or has no return address. It stays on screen until the next reload of the page.

"Change application" opens the form again in place of the application and the tiles. With the same identifier, only the key changes and the connected banks remain; with another identifier, the connected banks and their links are forgotten, because the new application cannot read them. "Cancel" closes the form without changing anything.

#### Connect a bank

> ⚠ **New bank: first link its accounts on Enable Banking.** "Link accounts" button on the page of your application, on the [Enable Banking panel](https://enablebanking.com/cp/applications). The connection panel of NovaCompte reminds you of this for any bank not yet connected. A bank connected without linked accounts shows "⚠ No account given" on its tile: link its accounts, then click "Renew".

1. Click the "+ Connect a bank" tile, the last one of the grid: the connection panel opens below the grid. NovaCompte reads the list of banks in France from Enable Banking; change the country if needed, and type part of the name in "Search for a bank" to find yours. A bank marked "(beta)" is recent at Enable Banking and the connection may fail.
2. Choose your bank: the length of the access it grants shows below ("Access granted for 180 days at most."). If the application has several return addresses, choose that of this installation in "Return address".

   !["Connect a bank" panel: country, search and list of banks, length of the access](/static/assets/aide/connexion-bancaire/banques-configuree.png)

3. Click "Connect to the bank": the page of your bank opens in a new tab. If nothing opens (window blocked), use the link "open the page of the bank".
4. On the site of the bank, identify yourself (with the usual validation of your bank) and accept the access.
5. The bank sends you back to the return address.
   - **With NovaCompte on an `https` server** whose `/retour-banque` address is declared in the application: NovaCompte opens in this tab and finishes the connection by itself ("Bank connected"). If it is locked, unlock it: the connection finishes just after. The tab left on the connection page sees it when you come back to it and closes its field. If the automatic finish fails, the return address is put in the field to paste into: correct it or click "Finish".
   - **Otherwise** (NovaCompte installed on your PC, or a server without `https`): the page may show a browser error or nothing at all, this is normal. Click in the address bar of this tab and copy the **complete** address: it contains `code=` and `state=`.
6. In the second case, go back to NovaCompte, paste the address in the field "Paste here the address of the page the bank sent you to", then click "Finish" (or press Enter). This field always stays available, even with the automatic return.

   ![Field where you paste the return address of the bank, with its explanations](/static/assets/aide/connexion-bancaire/banques-adresse.png)

The bank appears in the grid: its tile carries the end date of the access ("Authorised until ..."), and its detail opens below the grid with the list of its accounts, to be linked. Its logo is downloaded at that moment, when Enable Banking has one.

Do these steps in one go: the request opened by "Connect to the bank" is forgotten after one hour. An address already used, or coming from a forgotten request, is refused: start "Connect a bank" again. "Cancel" closes the panel; a request already sent expires by itself. To connect another bank, start again with the "+ Connect a bank" tile: each bank has its tile.

#### Link the accounts

In the detail of the bank (a click on its tile), each account it gave is listed with its name, its shortened IBAN (for example `FR76...0143`) and its type. For each one, choose in the "NovaCompte account" list the account it feeds, or leave "Do not import", the starting choice. The choice is saved at once, with no other button: the tile counts the linked accounts, the linked account gets its "Fetch" button, and the "From the bank" block appears in the Import tab.

![Connected bank: the current account linked to a NovaCompte account, the card left aside with its warning](/static/assets/aide/connexion-bancaire/banques-rattachement.png)

- The list only offers open accounts: first create the account in the Accounts tab if needed (see [Add an account](#add-an-account)).
- Two accounts of the bank cannot feed the same NovaCompte account: an account already taken is marked "(already fed)" and greyed out.
- To stop importing an account, go back to "Do not import". The transactions already imported stay.
- Once your accounts are linked, "Hide the accounts that are not linked", at the top of the detail, leaves only those you import. "Show the accounts that are not linked", followed by their number, brings them back. The choice is remembered for each bank. The button only appears if the bank has at least one linked account and one account that is not. After "Renew", all the accounts are shown again: the bank may have given new ones.

> **Cards.** An immediate debit card repeats the transactions of its current account: do not link it, each payment would be counted twice. Only link a card if it is a deferred debit card, to a NovaCompte account of the card type: see [Deferred debit card](#deferred-debit-card).

#### Fetch transactions

As soon as an account is linked, the Import tab shows at the top a "From the bank" block, one line per linked account: bank, account of the bank, NovaCompte account and date of the last imported fetch ("Never" at first). The same "Fetch" button, with its "Since" date, is also in the detail of the bank, Banks tab: it does the same reading and opens the Import tab on the preview.

!["From the bank" block of the Import tab, with a linked account](/static/assets/aide/connexion-bancaire/import-depuis-la-banque.png)

1. Leave "Since" empty, in general. The reading then starts 10 days before the last imported transaction of the account (by a file or by the bank): the bank sometimes books a transaction a few days after its date, and what is already there comes out as a duplicate without being imported again. With no imported transaction, the first reading goes back as far as the bank allows (two years at Boursorama). Enter a date to read another period; it cannot be in the future.
2. Click "Fetch". NovaCompte reads the bank (the activity bar shows "Reading the bank..."), then shows the usual preview, as for a file (see [Import tab](#import-tab)).
3. Check the preview: categories, duplicates, balance given by the bank, to compare with that of the account. Correct a category or a comment if needed.
4. Click "Import (N)". "Cancel" drops the reading without saving anything.

![Preview after "Fetch": summary, bank balance, rows left out and transactions to import](/static/assets/aide/connexion-bancaire/import-apercu.png)

What to know about the preview:

- **Rows left out.** Pending transactions (a card not yet debited) are not brought over: they will be at a later fetch, once booked by the bank. Rows in another currency, without a date or with an unreadable amount are also left out. The warning above the preview counts them ("Rows left out: 1 pending transaction.").
- **Description and memo.** The description is the first line sent by the bank ("VIR SEPA MME DUPONT CLAIRE", "PRLV SEPA ASSUREUR DU SUD"): it is the only one the bank gives for old transactions, so it stays the same from one fetch to the next, and both the memory of descriptions and the rules work with it. The following lines that say something (the reason for a transfer, "Loyer janvier" (January rent); the subject of a direct debit, "ASSURANCE HABITATION" (home insurance)) go into the memo of the transaction, which you can change in the preview. Mandate numbers (RUM), references and codes are not brought over.
- **Exact duplicates.** A transaction already received from the bank comes back with the same identifier: it is marked "Duplicate" and is not imported again.
- **Probable duplicates.** A transaction entered by hand or imported from a file (downloaded QIF or OFX) does not have the bank's identifier: when it looks like a received row (same amount, close date, similar description), the row is marked "Probable duplicate" and is only imported if you tick "Import anyway". Check them one by one.
- **Moving from files to the bank.** For the first fetch of an account fed by files until now, enter in "Since" the day after the last transaction imported by file: the transactions of the file and those of the bank do not have the same identifier, and a description that is too different could escape the probable duplicates.

The batch is recorded in the import history under the name `banque-<banque>-<date>.ofx`: it can be undone like a file, from the Import tab (see [Import history and undo](#import-history-and-undo)).

#### Renew, disconnect, erase everything

NovaCompte asks for one day less access than the bank allows (179 days at Boursorama, which allows 180); the tile of the bank and its detail show its end date ("Authorised until ...").

- **Renew**: "Renew", in the detail of the bank, redoes the connection before it expires, with the same steps as [Connect a bank](#connect-a-bank); the bank is already chosen in the list. The links are carried over, account by account. An account that the bank gives again moves to the new connection, with its link. The old connection is removed when it has no account left. Otherwise it keeps its tile with the remaining accounts: accounts not ticked this time on the site of the bank, or accounts belonging to another access (in a couple, the joint account moves to the last access connected, the others stay). Your links are not lost; disconnect the tile that is no longer useful.
- **Reconnect**: once the access has expired, the bank is marked "To reconnect", on its tile as in the Import tab (where "Open the Banks tab" replaces "Fetch"), and the button of the detail becomes "Reconnect". Same steps, links carried over. An access withdrawn on the bank's side (from its site or its application) only shows at the next reading, through a refusal from Enable Banking: reconnect the same way.
- **Disconnect**: after confirmation, NovaCompte forgets the bank and its links, and closes the access at Enable Banking. If Enable Banking does not answer, the bank is still forgotten in NovaCompte and the access expires by itself. Its logo is kept, for a reconnection.
- **Erase everything**: after confirmation, NovaCompte forgets the application, its key, all the banks, their logos and all the links. The application stays in your Enable Banking control panel: delete it there if you no longer want it.

In all cases, the transactions already imported stay; an import is removed from the import history.

#### If something goes wrong

The messages below are those that NovaCompte shows, under a field of the Banks tab, in the connection panel or in a message at the bottom of the screen. "..." stands for a name, a code or a text that varies.

| Message | Cause | What to do |
| --- | --- | --- |
| "uses unsupported scheme" (on the Enable Banking site) | The return address starts with `http://`. | Declare an `https` address, for example `https://localhost:8000/retour-banque`. |
| "Enter the application identifier, copied from the Enable Banking control panel." | The "Application identifier" field is empty. | Copy the identifier from the page of the application (it is also the name of the `.pem` file). |
| "Application identifier missing: copy it from the Enable Banking control panel." | Same cause, seen by the server. | Same thing. |
| "A file is chosen and a key is pasted: keep only one of them." | Both key fields are filled in. | Clear the text area, or remove the chosen file. |
| "Choose the .pem file of the private key, or paste its contents." | Neither a file chosen nor text pasted. | Choose the `.pem` file downloaded when you created the application. |
| "The key file could not be read." | The chosen file has been moved, deleted or cannot be accessed. | Choose it again, or paste its content in the text area. |
| "Private key unreadable: the .pem file downloaded from Enable Banking is expected." | It is not an RSA private key: another file, incomplete pasted text. | Choose the right `.pem` file. If it is lost, create a new application and declare it. |
| "Enable Banking refused the request (...): ..." | Enable Banking answered with an error, whose code and text follow. For example: identifier and key that do not match, application not yet active, account not linked in restricted mode, access withdrawn by the bank... | Read the text after the code. Check the application in the control panel (active, return addresses, linked accounts). If the error happens when reading an account, reconnect the bank. Nothing was saved. |
| "Enable Banking cannot be reached." or "Enable Banking cannot be reached: ..." | No internet connection, service unavailable or too slow. | Try again later: nothing was changed. |
| "Reading stopped at the bank: the bank sends the same key twice in a row." | The bank sends the same pages of transactions endlessly. | Try again later, or enter a more recent date in "Since". |
| "Reading stopped at the bank: the answer takes too long." | Reading the account (balances and transactions) took more than 45 seconds; each call to Enable Banking waits 20 seconds at most. | Enter a more recent date in "Since", then try again. Nothing was imported. |
| "POST /bank-sync/links/.../fetch failed: 504" (NovaCompte on a server) | The relay placed in front of NovaCompte (reverse proxy, for example Nginx Proxy Manager) stopped waiting for the answer: the reading lasted longer than its time limit (60 seconds by default with nginx, 90 with Nginx Proxy Manager). | Try again, or enter a more recent date in "Since". If it happens again, raise the read time limit of the relay to 120 seconds (`proxy_read_timeout 120s;` for nginx, in the "Advanced" tab of the host with Nginx Proxy Manager). Nothing was imported. |
| "Reading stopped at the bank: more than 500 pages of transactions." | Period too long for the bank. | Enter a more recent date in "Since". |
| "It is not active yet: in the Enable Banking control panel, link your accounts ("Activate by linking accounts")." | The application is still "Inactive". | Activate it with "Activate by linking accounts", not with "Request activation". |
| "It has no return address: add one in the Enable Banking control panel." | No "Redirect URL" declared. | Add one (see [Create your Enable Banking application](#create-your-enable-banking-application)). |
| "The Enable Banking application has no return address: add one in the Enable Banking control panel, then start again." | Same cause, when connecting to the bank. | Same thing, then start "Connect a bank" again. |
| "This return address is not declared in the Enable Banking application. Declared addresses: ..." | The chosen address was removed from the application after the panel was opened. | Close the panel with "Cancel", then open "Connect a bank" again. |
| "Bank connection not set up: first declare the Enable Banking application in the Banks tab." | The application has been erased ("Erase everything"), for example in another window. | Declare the application again. |
| "Invalid country: a code of two letters is expected, for example FR." | Country badly written (case of a direct call, the list only offers valid ones). | Choose the country in the list. |
| Your bank is not in the list | Enable Banking does not offer it for this country, or it is under another name (that of the group, for example). | Check the country, type only part of the name. Otherwise, keep using file import. |
| "Choose a bank in the list." | No bank chosen when you click "Connect to the bank". | Click your bank in the list. |
| "Bank in beta at Enable Banking: the connection may fail." | Information: the bank is recent at Enable Banking. | Try; if it fails, try again later. |
| "Bank "..." not found for the country FR." | The bank has disappeared from the Enable Banking list since it was shown. | Open "Connect a bank" again to reload the list. |
| The tile shows "⚠ No account given" and the detail "The bank gave no account" | The Enable Banking application is in restricted access ("Restricted") and no account of this bank is linked to it: only linked accounts can be read. | In the [Enable Banking panel](https://enablebanking.com/cp/applications), page of the application, click "Link accounts" and sign in to that bank. Check that its accounts appear under "Linked accounts", then click "Renew" in NovaCompte. |
| The return page does not display, or shows an error | That is expected: nothing answers at this address, only the address matters. | Copy the complete address from the address bar and paste it into NovaCompte. |
| The return page shows "Session expired: unlock NovaCompte" or "NovaCompte is locked" (NovaCompte on a server) | The declared return address is not `/retour-banque` (for example `/retour-enablebanking`): the server answers this way to any other address when this browser has no session. | Copy the complete address and paste it into NovaCompte. For the automatic return, declare `https://<nom du serveur>/retour-banque` in the Enable Banking application. |
| After the return from the bank, NovaCompte opens on the Banks tab with an error message and the address in the field | The automatic finish failed (code already used or expired, Enable Banking cannot be reached). | Read the message. Code expired or already used: start "Connect a bank" again. Otherwise, click "Finish" to try again. |
| "Paste the address of the page the bank sent you to." | The field is empty when you click "Finish". | Paste the address copied from the address bar. |
| "The return address of the bank is incomplete: the "code" or the "state" is missing." | The address was cut when copied, or it is not the return address (for example that of the bank's page). | Copy again the whole address of the page the bank sent you to. |
| "The bank refused the authorisation: ..." | Access refused or cancelled on the site of the bank; what follows is the error code of the bank. | Start "Connect a bank" again and accept the access right to the end. |
| "The bank refused the authorisation: server_error" | Error at the bank or at Enable Banking, not a refusal on your part. Seen on 10/12/2026 with Fortuneo, marked "beta" at Enable Banking (its connection there is still being tested). | Check that the accounts of this bank are linked on Enable Banking ("Link accounts"), then try again. If the error comes back, try again later: the connection of this bank at Enable Banking may be faulty. |
| "This address matches no connection in progress. Start the connection to the bank again." | The "state" of the address matches no request in progress: the address has already been used, the request is more than an hour old, or it was made elsewhere (another installation of NovaCompte, or before "Erase everything"). | Start "Connect a bank" again and paste the address of this new attempt. |
| "Bank connection cannot be read: ..." (in the Banks tab) | NovaCompte could not read the state of the connection in its database. | Click "Try again", or reload the page. |
| "NovaCompte accounts cannot be read: ..." | The list of accounts could not be read. | Reload the page. |
| "NovaCompte account not found." | The chosen account has been deleted in the meantime. | Reload the page and choose another account. |
| "The account "..." is closed: choose an open account." | The chosen account is closed. | Choose an open account, or reopen this one in the Accounts tab. |
| "The account "..." is already fed by "...". Two bank accounts cannot feed the same NovaCompte account." | This NovaCompte account already receives another account of the bank. | Choose another account, or first set the other one to "Do not import". |
| "Bank account not found." or "Bank connection not found." | The bank has been disconnected in the meantime (another window, reconnection). | Reload the page. |
| ""..." feeds no NovaCompte account: choose an account in the Banks tab." | The link has been removed in the meantime. | Choose the NovaCompte account in the detail of the bank, Banks tab. |
| "The NovaCompte account fed by "..." no longer exists or is closed: choose another account in the Banks tab." | The linked account has been deleted or closed. | Link another account in the detail of the bank, Banks tab. |
| "To reconnect", or "Connection expired: reconnect the bank in the Banks tab." | The access granted by the bank has ended. | Banks tab, "Reconnect" in the detail of the bank. The links are carried over. |
| "The bank gave no identifier for "...": reconnect the bank in the Banks tab." | The bank did not provide what is needed to read this account. | Reconnect the bank; if the message comes back, this account cannot be read. |
| "The start date cannot be in the future." | "Since" is after today. | Clear the field or enter a past date. |
| "Rows left out: ..." | Information: pending transactions, in a foreign currency, without a date or with an unreadable amount. | Pending transactions will come back once booked. Enter a transaction in a foreign currency by hand if needed. |
| Duplicate transactions after bringing over QIF files | The transactions imported from a QIF have a different description from the bank's. | Before importing, leave unticked the "Probable duplicate" rows already there. Afterwards, undo the import (import history) and redo it with "Since" set to the day after the last transaction of the QIF. |
| Each card payment appears twice | An immediate debit card is linked in addition to the current account. | Set the card to "Do not import", then undo its import from the import history. |

## Settings tab

The tab has five parts: the display, security, the Claude connection, backups, then the installed version. The connection to your banks has its own tab (see [Banks tab](#banks-tab)).

### Display and density

The "Language (Langue)" list sets the language of NovaCompte: **Français** (at the start) or **English**. The page reloads and everything follows: the screens, the messages, the dates and the amounts (`1 234,56 €` in French, `1,234.56 €` in English), the help and the review to print.

- The choice is kept with your accounts: each account folder has its own language. Before you enter the password, "Français" and "English", at the top of the lock screen, change it too.
- The icon near the clock, the menus on a Mac and the start-up messages follow the last language chosen, at the next start.
- Your data is never translated: names of accounts, categories, descriptions. A new folder receives its starting categories in the language used to create it.
- Still in French: the column headings of the CSV exports, a few descriptions NovaCompte writes in your accounts (for example the interest of a loan), the answers given to Claude and the two technical documents of the help.

The "Density" list sets the spacing of all the pages:

- **Compact** (default): tighter margins and rows, to see more transactions and accounts without scrolling;
- **Comfortable**: the more spacious layout of earlier versions.

The "Transaction order" list sets how the list of the Transactions tab opens:

- **Newest at the top of page 1** (default): sorted by date, descending. The latest transaction is the first row;
- **Newest at the bottom of the last page (like Money)**: sorted by date, ascending. The list opens on the last page and runs down to the last row, which is the most recent transaction. Earlier pages go back in time.

This choice applies again each time you change account or filter. A click on the "Date" header still reverses the order for the current view.

The "Amounts after unlocking" list sets the state of [discreet mode](#hide-amounts) when you enter your password (at start-up, after a lock or an expired session, or after a recovery with the recovery key):

- **As last used** (default): the amounts stay hidden or shown, as you left them;
- **Always hidden (discreet mode)**: the amounts are blurred as soon as the program opens, even if you had shown them before the lock. The eye makes them readable when you decide.

The choice applies at once and is remembered. On a touch screen, buttons and fields stay large enough for a finger, whatever the density.

### Several account folders

An **account folder** is a complete and independent data folder: its encrypted database, its key file, its password, its recovery key, its backups, its imported files and its settings. You can have as many as you want, for example "Personal accounts" and "Association", without mixing them: each has its own password, and a category or a rule created in one does not exist in the other.

NovaCompte keeps on your computer the **list of your folders**, with the name you give to each one, and **only one folder is open at a time**. At start-up, it asks straight away for the password of the last open folder: there is no choice screen to get past. To work on another folder, you change it, from the password screen or from Settings. You cannot open two folders at the same time.

The list and the names are stored in `%APPDATA%\New Money\settings.json`, like the choice of the data folder: they are not inside the folders themselves, and reinstalling NovaCompte does not change them.

#### Where the folder name is shown

- On the password screen, under the title: "Folder: <name>", with the "Change folder" link. As soon as the list holds two folders, the others are also offered under the "Unlock" button ("Or open another folder:"), each with its own "Open" button: one click is enough to change.
- In the application, next to the name NovaCompte in the menu (and in the top bar on a small screen), and in the title of the tab or window: "<name> - NovaCompte". This name appears only when the list holds **at least two folders**: with a single folder, nothing changes on screen.
- In the tooltip of the icon near the clock: "NovaCompte - <name> (address)". The tooltip is written when NovaCompte starts: after a rename, it keeps the old name until the next restart.

These names are shown only on the computer that runs NovaCompte. Another device on the network, or a server, sees neither the name, nor the path, nor the "Change folder" link.

#### Create a new folder

From the password screen ("Change folder" link, then "New folder") or from Settings > Security, "Account folders" card ("New folder" button):

1. Give a **name** (1 to 60 characters, different from the name of any other folder in the list, ignoring capitals): for example "Association".
2. Check the **location**. It is proposed next to the default data folder, in the form `C:\Users\<you>\Documents\NovaCompte - Association`, and follows the name as long as you do not change it. You can change it with "Browse..." or by pasting a full path.
3. Click "Create and open". NovaCompte restarts on the usual assistant: password, recovery key and, if you wish, restore of a [full export](#full-export) instead of a new database.

The folder must be **empty or not exist yet**. NovaCompte refuses it in these cases, without creating anything:

- it already holds a NovaCompte database: "This folder already holds a NovaCompte database: use Open an existing folder.";
- it is not empty: "This folder is not empty: choose an empty folder or a new name.";
- it is inside another folder of the list, or holds one: "The new folder and the folder "<name>" must not be inside one another: choose a separate folder. Nothing was created.";
- it is in the program folder, or its path is not complete: as at the first start.

A folder on a network share is flagged as at the first start, and you can use it anyway ("Use this folder anyway").

A new folder starts with Claude access **off**: you turn it on in the Settings of this folder (see [AI assistants](#ai-assistants)).

#### Open an existing folder

To add to the list a folder that already holds a NovaCompte database (created on another computer, or removed from the list earlier): "Change folder", then "Open an existing folder" on the password screen, or the button of the same name in the Settings card. Point to the folder; the name is optional, and if you leave it empty, the name of the folder on the disk is used. If the folder is already in the list, it is simply opened. A folder without a database is refused: "No NovaCompte database in this folder: to create one, use New folder."

#### Switch from one folder to another

- **From the password screen**, at start-up or after a lock: "Change folder" shows the other folders, from the most recently opened to the oldest, with their path and the last time they were opened ("Last opened on DD/MM/YYYY", or "Never opened"). One click on "Open" is enough. A folder whose disk is missing is marked "Not found" and has no button. The "Back" link returns to the password screen. This screen does not need the password: this is on purpose, so that you can leave a folder whose password you have lost. Rename, remove and delete stay reserved to Settings, so after the password (and deleting a folder also asks for the password of that folder).
- **From Settings**: the "Account folders" card (Settings > Security) lists all the folders, one per row: the name (with "Open now" or "Not found"), the path, the last time it was opened, and the possible actions. "Open" asks for confirmation: `Open "<name>"?`, "NovaCompte will restart and the current session will be closed."

| Row | Actions |
| --- | --- |
| Open folder | Rename, Delete for good |
| Other folder present on the disk | Open, Rename, Remove from the list, Delete for good |
| Folder not found | Locate, Rename, Remove from the list |

Changing folder **locks NovaCompte, records the wanted folder, then restarts it**: the current session is closed, and what was not saved in a form is lost. The page says what is happening: `NovaCompte will restart to open "<name>".`, then `Opening "<name>"... NovaCompte is restarting, wait a few seconds.`, with the activity bar at the top of the screen.

- **With the usual icon and shortcut** (the launcher), NovaCompte starts again by itself and the page reloads on its own, on the password screen of the new folder, a few seconds later.
- **With `start.bat`**, NovaCompte does not start again: the page says "Start NovaCompte again" and "NovaCompte has stopped. Start it again, then reload this page.", with the name of the chosen folder. Start it again, then reload the page.
- If the page waits too long, it says so: "NovaCompte does not restart: start it again, then reload this page.", with a "Reload" button.

A folder stays open until NovaCompte has restarted: in the list, "the open folder" is always the one NovaCompte is running on, even just after you have chosen another one.

#### Rename a folder

In the Settings card, "Rename" on the row of the folder. The same name rules as for creation apply. The name is only used for display: **nothing changes on the disk**, the folder keeps its name and its location. The possible messages: "The name of the folder cannot be empty.", "The name of the folder cannot be longer than 60 characters.", "Another folder already has this name."

#### Remove a folder from the list

"Remove from the list" on a folder other than the open one: the confirmation gives the path (`Nothing is deleted. The files stay in <path>.`). The folder disappears from the list, its files stay on the disk, and you can add it again later with "Open an existing folder". The open folder cannot be removed: "The open folder cannot be removed from the list: open another one first."

#### Locate a moved folder

If the disk is unplugged, or if the folder has been renamed or moved in File Explorer, it stays in the list, marked "Not found", and it does not open. Plug the disk in again, or click "Locate" in the Settings card, then point to the new location: the chosen folder must hold its NovaCompte database ("No NovaCompte database in this folder: choose the one that holds your data.") and must not already be in the list ("This folder is already in the list."). The folder keeps its name, and nothing is moved or opened. "Locate" is offered only for a folder that really cannot be found.

To move the open folder yourself to another disk, "Move my data" (see [Data location](#data-location)) copies everything and keeps the name of the folder in the list.

#### Delete a folder for good

"Delete for good" erases from the disk **any folder of the list**, open or not, with all its content, provided you give its name and **its own password**. A folder that is not found (disk unplugged) cannot be deleted: only "Remove from the list" is offered for it. For a folder whose password is lost, remove it from the list and erase it in File Explorer.

The window that opens shows what will be erased: the path, the database and its key file, the number of backups, of imported files and the log; then the other folders of the list, which are not touched. If the folder is on a network share, the window reminds you that the recycle bin of the file server may keep a copy. For the open folder, the "Make a full export first" button starts the [full export](#full-export) without closing the window: check that the file has arrived before you go on. For another folder, this button is not offered (the full export covers only the open folder): open it first if you want to export it.

To confirm, you must:

1. **type the name of the folder again**, exactly as it is written in the list: the "Delete for good" button stays greyed out as long as the name is different;
2. enter the **password of this folder**, the one of the folder you are deleting, not necessarily the one of the open folder. It is checked as for a password change: after several mistakes, NovaCompte makes you wait (1, 2, 4, 8, 16 then 30 seconds) before the next try. This delay is the same, whichever folder's password you are trying.

For a folder that is not open, there are three cases, which the window states as soon as it opens:

- **the folder has its key file**: the window asks for "the password of this folder, not the one of the open folder". It is checked with the key file of this folder, without opening its database;
- **the folder was never set up**, that is, a folder that holds no data yet (no key file, no database, no backup, no imported file, for example a "New folder" whose assistant was not finished; only a log may be there): it has no password, the name is enough and the password field is not shown;
- **the password cannot be checked**: the key file is unreadable, or it is missing although the folder holds data (a database, backups, which can still be read with the recovery key, imported files or other files in `data`), or NovaCompte cannot read the folder. NovaCompte then cannot delete it: remove the folder from the list, then delete it yourself in File Explorer. The window explains this, without a confirmation button: "The password of this folder cannot be checked: its key file is missing or unreadable. Nothing was deleted. Use Remove from the list, then delete the folder yourself in File Explorer."

The deletion is **final: nothing goes to the recycle bin**. It is refused, without erasing anything, in these cases:

- the folder holds something else than what NovaCompte stores there (`data`, `backups`, `imports`, `logs`, and the work folder of a move). The refusal names what is in the way, ten items at most, and the window lists them as soon as it opens: "This folder holds something else than NovaCompte files: <items>. Nothing was deleted: move or delete these items yourself, then try again." This is what protects your own files, if you had chosen a folder where you keep other things;
- it holds a link or a junction, at any level: NovaCompte never follows a link, it refuses instead;
- it is the same folder on the disk as another folder of the list (the open folder included), or one is inside the other.

**A folder that is not open** is erased without interrupting anything: NovaCompte does not lock and does not restart, and the open folder stays open. The window closes, the list is updated and "Folder deleted" appears. If a file resists, the "Deletion not complete" message appears as below and the folder stays in the list; if the list cannot be updated after the deletion, a message asks you to remove the folder from the list.

**For the open folder**, when all is in order, NovaCompte locks itself, erases the files then the folders, removes the folder from the list and restarts on **the most recently opened folder among those that remain and still exist**. If none remains, it goes back to the screen of the first start. Under `start.bat`, it stops: "Folder deleted: start NovaCompte again".

NovaCompte first waits for the end of the actions that still use the database (a page that is saving, a call from Claude). If they do not finish within ten seconds, or if a Money import or a restore is running, the deletion is refused: "Another action is in progress: try again in a moment". If the folder is no longer on the disk at the time of deletion (disk unplugged), it is refused too ("Folder not found: ..."), and the folder stays in the list. In these cases nothing is deleted. **A refusal that comes once NovaCompte is locked** (the wait for running actions, or a change in the folder during the check) leaves it locked: close the window, unlock the folder and start again.

The database is erased first: if a program holds that file open, nothing is deleted. If another file is held open by another program, NovaCompte erases all it can and states what remains: "Deletion not complete: these items of the folder <path> could not be deleted: <items>. All the rest was deleted. The folder stays in the list: close the programs that use these items and delete them yourself, then remove the folder from the list." As the database and the key file are already erased, the folder can no longer be opened: NovaCompte keeps running but **locked**. Click "Change folder" to open another one, then remove the half-deleted folder from the list, and erase what is left of it in File Explorer. If the deletion succeeded but the list could not be updated, a message says so: start NovaCompte again, then remove the folder from the list if it is still there.

#### What goes with the folder, what stays with the computer

| Goes with the folder | Stays with the computer |
| --- | --- |
| Database, key file, password, recovery key | List of folders and their names |
| Settings, rules, categories, connected banks | Claude tokens (a fingerprint, never the token itself) |
| Claude access ("Let AI assistants access NovaCompte") | Fallback log, when no folder can be reached |
| Backups, imported files, log | Only one NovaCompte at a time, and its port |

In practice: changing the password, importing or restoring a backup concerns only the open folder; the same Claude works on all the folders (see [AI assistants](#ai-assistants)), but sees only the one that is open.

#### On a server

A NovaCompte server (Docker) has **only one folder per container**: the folder is set by `NEWMONEY_DATA_DIR`, the list does not exist, and the "Account folders" card, the "Change folder" link and all the routes of this function are absent or refused. For two separate account folders on a server, run two containers, each with its own volume (see [Install NovaCompte on a server](#install-novacompte-on-a-server)).

### Security and password

Since version 2.0.0, your data is encrypted: the database, its backups and the export can be read only with your password or your recovery key. There is no mode without a password. Even if someone copies the NovaCompte folder to another disk or to a NAS, nobody can read your data without one of the two.

The "Security" section of the Settings tab lets you change the password (enter the old one, then the new one twice: your recovery key does not change), set the idle time after which NovaCompte locks (from 5 to 120 minutes) and lock the application at once. Changing the password signs out the other browsers and devices: they must enter the new one. The section also shows where your data is (see [Data location](#data-location)), which is the folder to back up as a whole, database and key file together, and lists any unencrypted copies (backups, and copies of statements in the `imports` folder), which you can delete.

#### First start

At the first start, after the choice of the data folder (see [First start and choice of the folder](#first-start-and-choice-of-folder)), an assistant appears before any other screen:

1. A short explanation, then "Start". If you come from Microsoft Money, tick "I come from Microsoft Money": the assistant then gains a step at the end (see [Bring over your Microsoft Money history](#bring-over-your-microsoft-money-history)).
2. Choose a password of at least 12 characters, with no other rule, and enter it twice. You will be asked for it each time NovaCompte starts. It cannot be found again without the recovery key.
3. NovaCompte shows your **recovery key**, only once. Print it ("Print") or save it ("Download as .txt"), then store it away from the computer (safe, binder, USB stick). Tick "I have put my recovery key in a safe place" and enter the first four groups of the key to confirm.
4. If an unencrypted database already existed (the case of an update), the assistant encrypts it in place. A plaintext safety copy is made first, and if something fails your original database stays intact. The assistant then lists the plaintext copies in the backups folder and offers to delete them.

On a new installation, with no database in the `data` folder, "Restore a full export" puts back into this folder all the data of a [full export](#full-export): choose the `.zip` file and enter the password that was in use at the time of the export. The "I already have a database" button lets you take up an existing encrypted database: choose its file (`newmoney.db` or a backup), enter its recovery key and choose a new password. This option never overwrites a database that is already there.

#### Data location

The "Data location" card in Settings > Security shows the folder where NovaCompte keeps the database, the backups and the imports of the open account folder, and lets you move it.

To switch to **other data** without moving anything (for example a "demo" folder and your real folder), this is not the place: use the "Account folders" card, just above, or the "Change folder" link of the password screen (see [Several account folders](#several-account-folders)). It replaces the old button that opened another folder and its list of recent folders: each folder of this list now has a name, and you can rename it, remove it from the list or delete it.

**Move my data** copies the data of the open folder to another folder and carries on with it. The folder keeps its name in the list and only changes its path:

1. Click "Browse..." to choose the new folder in the Windows window (or paste its full path), then click "Move my data". As at the first start, the folder cannot be inside the program folder and a network share is flagged; but a folder that already holds a NovaCompte database is refused, so that nothing is overwritten.
2. NovaCompte locks the database, copies the content of `data`, `backups` and `imports`, checks each file, then restarts. You must enter the password again afterwards. If an action is in progress (a Money import, a restore, a request that still uses the database), it asks you to try again in a moment. As at the first start, the card then flags the unencrypted files of the new folder (Money extraction, imported statements, plaintext backups): the page then waits for you to click "Reload the page", to give you time to read.
3. The old folder is not deleted by itself: the card offers "Delete the old folder" (tick box, never ticked in advance). Only the files that were copied are deleted; if anything else is left in the old folder, nothing is deleted and the files concerned are listed. You can also delete it yourself after checking.

The move is possible only from the computer that runs NovaCompte. Only one old folder is remembered: after a second move, you delete the first old folder by hand.

#### Conversion of the existing database and plaintext copies

The plaintext copies in the `backups` folder (including the safety copy made just before the conversion) can be read by anyone as long as they exist. In the assistant, nothing is ticked by default: you can keep them while you check that your encrypted database is correct, then tick those to delete. The same list stays available later in Settings > Security, "Unencrypted copies" card. This card also lists the copies of statements kept in plaintext in the `imports` folder by old versions (names starting with `imports/`). In this card, tick the copies to delete then "Delete the selection", or choose "Delete all" to delete all of them without ticking them. In both cases, a window says how many copies are going to be deleted and nothing is deleted without your agreement.

If a key file is already next to the plaintext database (for example because you put back into `data` the plaintext copy made before a first conversion), it is not overwritten: NovaCompte renames it `newmoney.keys.<date_heure>.json.old` in the `data` folder and the assistant tells you. Keep this file: with your old password, or failing that your old recovery key, it opens the encrypted backups made before this new conversion. The new recovery key does not open them.

Only the unencrypted `newmoney_*.db` files of the backups folder can be deleted in this way. Reminder: the copies already sent to a NAS, an external disk or a cloud stay readable; delete them there, NovaCompte has no access to them.

#### Automatic lock

NovaCompte locks itself after 15 minutes without activity (you can set 5 to 120 minutes in Settings > Security). It also locks when you click "Lock" in the menu, or "Lock now" in Settings.

- These count as activity: the keyboard, clicks, scrolling (mouse wheel), and the questions Claude asks NovaCompte. The automatic screen refreshes do not count: a tab left open and forgotten therefore locks in the end. During the first-start assistant, once the password is created, your activity counts too: copying the recovery key at your own pace does not lock the assistant. If NovaCompte locks anyway before the plaintext copies are deleted, the assistant says so, nothing is deleted, and the password is asked again; you can still delete the copies from Settings > Security.
- Once locked, NovaCompte answers nobody: the lock screen appears and you must enter the password again. Unsaved work in a form may be lost.
- If the disk is full, NovaCompte opens anyway and says at the top of the screen that the automatic backup was not made: free some space, then create a backup in Settings.
- Your password opens a session for the browser that entered it, and for that browser only. A session with no activity during the delay expires, even if Claude or another device keeps NovaCompte unlocked. Closing the browser ends its session. Another device on the local network (`start.bat 0.0.0.0` mode) must enter the password in turn; it is never unlocked just because the PC is.
- After several wrong passwords in a row, NovaCompte makes you wait before the next try: 1, 2, 4, 8, 16 then 30 seconds. The delay is counted per device and never becomes a permanent block. An extra limit applies to the devices never used with this folder, all together: after 30 wrong tries, one try every 10 seconds. Your usual devices are not concerned.
- Each time NovaCompte starts (and each time the server restarts under `start.bat` or `restart.bat`), it is locked: the password is asked again. "Lock" also exists in the menu of the icon near the clock; a page that is already open notices it only at its next action.

#### Forgotten password

On the lock screen, click "Forgotten password?", enter your recovery key (capitals or small letters, with or without hyphens or spaces, it does not matter; a 0 typed instead of an O, or an 8 instead of a B, is corrected automatically) and choose a new password. Your data is kept. A typing mistake in the key is detected before any try.

Without your recovery key, your data cannot be recovered: there is no way around the encryption, neither for you nor for anyone else. Do not lose this key.

The recovery key is also used when the key file (`newmoney.keys.json`) is lost or damaged: the lock screen says so and offers to open the database again with the key, then to create a new key file.

#### Encrypted backups and the `data` folder

- The backups of the `backups` folder and the export ("Export the database") are encrypted with the key of your database. Your recovery key opens any of them, even a backup made before a password change.
- The key file is not in the backups. The `data` folder of your data folder holds the database (`newmoney.db`) and the key file (`newmoney.keys.json`): back them up together, this is what you copy to your backup disk or your NAS. The exact path is shown in Settings > Security. Keep the database itself on a disk of this computer and put only your copies on the network.
- Restoring an old unencrypted backup is accepted: it is encrypted on the way with the key of your database.
- A backup encrypted with another key is refused with the message "backup encrypted with another key: use the recovery key of this database": it comes from another database, or from a database whose key has been replaced. If it dates from before a new conversion, it opens with the old recovery key (on an empty installation, "I already have a database" button), or with the old `.old` key file and the old password: with NovaCompte stopped, set aside the current `data` folder, put the backup in an empty `data` folder under the name `newmoney.db` and the `.old` file next to it under the name `newmoney.keys.json`, then unlock with the old password.
- Run only one NovaCompte at a time on the same data folder.

#### Database from a more recent version

A database opened by one version of NovaCompte no longer opens with an older version, which could damage it. NovaCompte then shows "This database comes from a more recent version of NovaCompte: update NovaCompte to open it. Nothing was changed." This happens if you reinstall an old version, or if you open the same folder from two computers and only one is up to date. The message is the same when you restore a backup or a full export that comes from a more recent version.

Your data is intact: install the latest version of NovaCompte on this computer, then try again. This check has existed since version 3.2.0. Versions 3.1.0 and earlier do not make it: do not let them open a database that has already moved to 3.2.0.

When a new version of NovaCompte must update the database, it first keeps a copy named "avant mise à jour de la base" (before database update) (Settings > Backups). The "Clean up" button never deletes it. If the copy cannot be written, for example because the disk is full, NovaCompte does not open and changes nothing: free some space, then try again.

**Go back to the previous version.** Put the copy back by hand first, then open the old version. A version 3.2.0 or later refuses the updated database from the password screen. Version 3.1.0, however, opens it without warning: do not start it before step 5. The transactions entered since the update are not in this copy.

1. Quit NovaCompte.
2. In the `data` folder of your data folder, rename `newmoney.db` to `newmoney-recent.db`. Do not touch `newmoney.keys.json`.
3. In the `backups` folder, copy the file `newmoney_<date>__avant mise à jour de la base.db` and paste it into the `data` folder.
4. Rename this copy to `newmoney.db`.
5. Install the old version, then open NovaCompte with your usual password.

#### The Claude token

Since version 2.0.0, Claude needs an access token to talk to NovaCompte, in addition to the switch of the Settings tab. Since 3.0.0, Claude Desktop and Claude Code each have their own: regenerating one no longer cuts off the other. The token you had before becomes the Claude Desktop one, so there is nothing to redo for the extension (see [AI assistants](#ai-assistants)). If NovaCompte is locked, Claude receives the message "NovaCompte is locked: unlock the application".

On a server (see [Install NovaCompte on a server](#install-novacompte-on-a-server)), the reverse proxy provides HTTPS. On the PC, the traffic stays in HTTP, including in network mode: the password protects the data on the disk and the access to it, but what travels between the PC and another device is not encrypted. Keep this to a home network you trust.

### AI assistants

This is where you allow Claude, or another AI assistant, to access NovaCompte. Each way of connecting has its own access token:

- **Claude Desktop**, the desktop application: conversations, Cowork and its Code tab. This is the normal way, with the NovaCompte extension ("Claude Desktop" card).
- **Claude Code** in a terminal or in VS Code: for developers only, it is stored in the folded "Advanced mode" block. You do not need it if you only use Claude Desktop.
- **Another assistant** (LM Studio, VS Code, Cursor...): "Another assistant" card, see [Another assistant](#another-assistant). All these assistants share a single token.

**Take care, your data then leaves your home**, as the box under the switch reminds you. An online assistant, Claude included, sends its publisher what it reads in your accounts: balances, transactions, descriptions. Turn this access on only if you accept that. A model that runs on your computer, for example in LM Studio, keeps them at home.

A token is shown only once: NovaCompte keeps only a fingerprint of it and cannot show it again. Regenerating the token of one client stops its old token at once, but does not touch the others.

1. Turn on the "Let AI assistants access NovaCompte" switch. The state changes to "On".
2. Install the extension in Claude Desktop (see [Claude Desktop](#claude-desktop)), or connect Claude Code (see [Claude Code (advanced mode)](#claude-code-advanced-mode)).
3. Click "Test" to check that everything works. If you have not just created a token, paste the one from your Claude configuration into the "Token to test" field: the test then says whether this token is still valid.
4. In a new conversation, ask for example: "Where do I stand this month?"

Under the "Test" button, a line shows the last accepted access and the last refusal since NovaCompte started, with the client that made them; each card also recalls the last access of its client. An "Invalid MCP token" refusal more recent than the last access (line in red) means that a client keeps an old token: paste the token into the extension again, or reconnect Claude Code.

After a NovaCompte update (or if it was stopped), a Claude conversation or session that was already open may lose the NovaCompte tools: open a new one. This is handled by Claude, not by NovaCompte.

#### Claude and the account folders

With several account folders (see [Several account folders](#several-account-folders)), **the same Claude serves all the folders of the computer**: you do not have to reconnect Claude Desktop or Claude Code when you change folder. The Settings card reminds you: "Connecting an assistant applies to every folder of this computer; access is turned on folder by folder."

- **Access is turned on folder by folder.** The "Let AI assistants access NovaCompte" switch is stored in the database of each folder. A new folder starts with it off: Claude is refused there until you have turned it on in Settings, once this folder is open and unlocked.
- **Claude sees only the open folder**, and only if this folder is unlocked. It cannot change folder.
- **Claude is told which folder is open**, in three places: in the instructions that the server gives it at connection (`Ce serveur donne accès au dossier de comptes "<nom>" de NovaCompte. Un seul dossier est ouvert à la fois ; chaque réponse d'outil rappelle lequel.`, which means: this server gives access to the account folder "<name>"; only one folder is open at a time and each tool answer says which one), in a last line of each tool answer (`Dossier de comptes ouvert : "<nom>".`, open account folder), and in the refusal messages (for example "NovaCompte est verrouillé : déverrouillez l'application (dossier "<nom>")", which means: NovaCompte is locked: unlock the application (folder "<name>")). The reminder in each answer follows a rename at once; the connection instructions keep the old name until NovaCompte next restarts. After a change of folder, open a new conversation: NovaCompte has restarted, and a conversation that was already open may have lost its tools.
- **A token that is created, replaced or deleted is so for all the folders.** The token stays with the computer: "Create the token", "Connect Claude Code" or a regeneration make the old token of this client unusable everywhere, and the confirmation reminds you ("The old token will stop working in every folder."). A deleted token is no longer accepted in any folder. The tokens of the other clients are not touched.
- **The update cuts nothing off.** The token you already had keeps working. Its fingerprint is copied once to the computer, when you unlock a folder that NovaCompte already knew before the update, and the Claude already connected then works on all the folders. A folder added since (opened from another place, imported database, restored export) never copies its token: an old token specific to this folder stays valid in this folder only, as long as you have not created or deleted the token of this client from Settings. As soon as you create or delete the token of a client, only the token of the computer counts for that client, in all folders.
- **Only a fingerprint of the token is kept** (SHA-256), in the settings file of the computer; the token itself is never written, and it is shown only once, when it is created. This file is not encrypted (see the security note of the architecture documentation).
- **On a server**, nothing changes: the tokens stay in the database of the container, and there is only one folder per container.

#### Claude Desktop

Claude Desktop (the desktop application) has its own configuration, separate from Claude Code. Everything happens in the "Claude Desktop (desktop application)" card.

The NovaCompte extension is delivered with the application: the file `newmoney.mcpb` is installed in the `Claude Desktop` folder of the NovaCompte folder. To install it in Claude Desktop:

1. Click "Create the Claude Desktop token", then "Copy the token". If you already had a token before version 3.0.0, that is the one: the extension already installed keeps working, and you regenerate it only if you have lost it.
2. Click "Open the extension folder": Windows File Explorer opens with the file `newmoney.mcpb` selected, and its path is shown under the buttons.
3. Click "Copy the installation command", open a PowerShell window (Start menu, type PowerShell), paste the command and press Enter. It has this form: `claude-desktop.exe 'C:\...\newmoney.mcpb'`. Claude Desktop comes to the front and asks "Install the extension?": confirm. Node.js is not needed, it is supplied with Claude Desktop.
4. Paste the token into the field that asks for it. The server address is already filled in. Claude Desktop asks you to confirm saving: click "Save".
5. Open a new conversation.

Do not double-click the file `newmoney.mcpb`: with Claude Desktop installed from the Microsoft Store, Windows cannot open it and asks which application to use (close that window). Since its version 6, Claude Desktop also no longer has an Extensions page in its settings: the command is the path checked on 03/12/2026 with version 6.28899.6.0. If PowerShell answers that `claude-desktop.exe` cannot be found, Claude Desktop is not installed on this computer, or not from the Microsoft Store.

When NovaCompte runs on a server (or from another computer on the network), there is no folder to open: click "Download the extension", then run the command shown, which points to the file in your Downloads folder (`claude-desktop.exe "$env:USERPROFILE\Downloads\newmoney.mcpb"`). If your browser saved it elsewhere or under another name, correct the path.

If NovaCompte runs on a port other than 8000, or if it is started from the source code, the button writes a file with the right address in the `Claude Desktop` folder of your data folder, and opens that one. The folder opens only on the computer that runs NovaCompte: from another device on the network, use "Download the extension".

The extension does not contain the token: Claude Desktop keeps it on its side. After you regenerate the Claude Desktop token, open the settings of the NovaCompte extension in Claude Desktop and paste the new token. If NovaCompte was stopped and then started again, the extension reconnects by itself; if it is not running, locked or if the token is refused, Claude receives a message in French that says so. Do not install both the extension and the `newmoney` entry described below.

**On a Mac**, "Open the extension folder" shows the file `newmoney.mcpb` in the Finder; there is no PowerShell command. Give this file to Claude Desktop, then paste the token. This path has not yet been checked on a real Mac.

The other methods are stored under "Other methods (without the extension)", at the bottom of the card.

With the script, on Windows, without the extension (you then need Node.js: check with `npx -v` in a terminal):

1. Create or regenerate the Claude Desktop token: it is then inserted into the script. Otherwise, the script asks you for it.
2. Click "Copy the installation script", paste it into a PowerShell window and press Enter. The script finds the right configuration file (its location changes with the version of Claude), makes a backup of it, adds the `newmoney` entry without touching your other servers, then checks that NovaCompte accepts the token.
3. Quit Claude completely (icon near the clock, then Quit; closing the window is not enough), start it again, then open a new conversation: a conversation that is already open does not see the new tools.

Manual installation:

1. In Claude Desktop, open Settings, Developer, "Edit Config". This button always opens the right file.
2. Paste the entry shown ("Copy the entry") inside `"mcpServers": { ... }`, with a comma after the previous entry if there is one. If the file is empty, use "Copy the complete file" instead.
3. Save, quit Claude completely, start it again and open a new conversation.

If `newmoney` does not appear in Settings, Developer, the entry is not in the file that Claude reads, or the file is no longer valid JSON: Claude then shows no error. If it appears as failed, the log `mcp-server-newmoney.log`, in the `logs` folder next to the configuration file, gives the reason. Do not use "Add custom connector" in Claude: these connectors are called from Anthropic's servers, which cannot reach your computer.

#### Claude Code (advanced mode)

For Claude Code in a terminal or in VS Code, open the "Advanced mode: Claude Code (terminal, VS Code)" block, closed by default. Everything it contains touches only the Claude Code token.

- **Connect Claude Code**: NovaCompte creates the Claude Code token and registers itself in Claude Code, with the `claude mcp add` command of Claude Code (user scope, valid for all projects). Then open a new Claude Code session, or choose Reconnect in `/mcp`. A new click replaces the Claude Code token, without touching Claude Desktop. The button appears only if Claude Code is installed on the computer that runs NovaCompte, and works only from that computer.
- **Remove from Claude Code**: removes the `newmoney` entry from Claude Code and deletes the Claude Code token.
- **Connection by hand**: if Claude Code is elsewhere, or if the automatic connection fails (the message says so, and the token is then shown), click "Create the Claude Code token", then copy the command, which contains this token, and run it in a terminal.
- **.mcp.json file**: to place at the root of a project ("Copy" or "Download"), with the Claude Code token.

#### Another assistant

The "Another assistant" card connects NovaCompte to an AI assistant that is not Claude, provided it accepts MCP servers (the common way for an assistant to use a piece of software).

1. Turn on the "Let AI assistants access NovaCompte" switch.
2. Click "Create the token for your assistant". It is shown only once, and it is inserted at once in the text to copy.
3. Choose your assistant: "LM Studio, Cursor", "VS Code", or "Another one, by hand", which gives only the address and the authorisation header.
4. Click "Copy", then paste the text into the MCP configuration of your assistant (most often an `mcp.json` file). If it already holds servers, add only the `newmoney` entry.
5. Open a new conversation and ask: "What are my accounts?"

All your other assistants share this token. Regenerating or deleting it ("Delete the token") therefore cuts them all off, but never touches Claude.

What can connect, according to the documentation of each assistant read on 20/12/2026:

| Assistant | NovaCompte on your computer | NovaCompte on an HTTPS server |
| --- | --- | --- |
| LM Studio, Cursor, VS Code | Yes | Yes |
| Le Chat (Mistral), in a browser | No: it cannot reach your computer | In principle, with the token ("Bearer" type) |
| ChatGPT, in a browser | No | No: it does not accept this type of token |

**Where does your data go?** An online assistant sends its publisher what it reads in NovaCompte: balances, transactions, descriptions. A model that runs on your computer, for example in LM Studio, keeps them at home.

**What it can do.** Another assistant receives the same tools as Claude (see [What Claude can do](#what-claude-can-do)), including those that change your data. Whether it asks for your agreement before a change depends on the assistant: a small model may forget or get it wrong. Check what it does, and make a backup before a first try.

### What Claude can do

Claude works through tools, each one read (it looks) or write (it changes). On its own, Claude categorises nothing and creates no rule without your approval, and it deletes no account. It merges or deletes a category only if you ask it to (see below).

When you ask it to, Claude can correct transactions:

- change the category or the memo of a transaction (for example "Put the Lumys Photo transaction of 2 November in Miscellaneous" or "Add the memo Christmas present to yesterday's Fnac purchase"). The date, the amount and the description do not change; giving a category to a transfer makes it an ordinary transaction, as in the Transactions tab;
- correct the amount of one or more transactions, for example lost cents or a wrongly entered amount. As for a deletion, Claude must first show you the list of the transactions with their new amount and wait for your agreement. The corrections of one request go together, with a single backup of the database just before (Settings > Backups): to go back, that is the one to restore. It is all or nothing: if one row is refused, nothing is corrected and Claude tells you which one and why. Only the amount changes; the other side of a linked transfer takes the opposite amount. The amount of a split transaction is corrected in the application, with its split;
- change the split of a transaction, for example move part of a purchase from Bills > Electricity to Home > Works, share out the amount differently between the parts, or split a transaction that was not split. Claude first reads the current parts, shows you the before and after, and waits for your agreement. The total amount does not change: the sum of the parts must equal it. A backup of the database is made just before (Settings > Backups). Removing a split is still done in the application;
- delete transactions, for example the duplicates left by an import. Claude must first show you the exact list and wait for your agreement. A backup of the database is made just before (Settings > Backups), and nothing is deleted if a transaction number is unknown.

When you ask it to, Claude can also tidy up your categories:

- merge one category into another, like the [Merge](#merge-two-categories) button of the Categories tab: transactions, splits, rules and payee memory move to the chosen category, without the transactions becoming "manual category", with a backup just before. Claude must first tell you what will be moved and wait for your agreement. The same refusals apply: sub-categories to merge first, different direction, archived target category, categories of the Loans tab;
- delete a category that nothing uses any more, for example a parent category emptied by merges. A category that still holds transactions, splits or rules must be merged or archived.

Since version 3.0.0, Claude also has access to the Investments tab. It reads your securities accounts, their lines (number, price, value, amount invested, gain), their journal and the recorded prices. At your request, it can:

- enter a purchase, a sale or a statement, correct it, or record a complete statement in one go, with the same checks as the application: a sale that would exceed the units held is refused and nothing is recorded;
- create a security, or note prices at a date (never in the future);
- delete movements from the journal, after showing you the exact list and getting your agreement, with a backup of the database just before;
- enter an ordinary transaction on an account (tool `create_transaction`), for example an adjustment: never a transfer between two accounts.

Example: "My PEA Fortuneo (French share savings plan) was entered as statements although the securities were bought with its cash: replace them with purchases at cost price." A purchase lowers the cash of the account; a statement does not.

Before an important action or a series of changes, Claude can also create a **named backup** (tool `create_backup`), for example "before deleting Boursorama duplicates": one single point to return to for the whole series, easy to find in Settings > Backups, and never deleted by the "Clean up" button. You can ask it to ("Make a backup before you start"). Claude never restores a backup: you do that yourself, in the Settings tab.

Claude can also help you build your reports and your dashboard: ask for example "Make me a report of expenses by category over 12 months and put it as areas on the dashboard", or "Show me the complete flow of the year as a Sankey". These changes apply at once, without approval: a report or a block touches no transaction and can be removed in one click. Claude cannot delete a report while a block shows it. Open the Dashboard tab again to see the result. The application must be running for Claude to reach it: with the installed application, open its window before you ask your question (it stays active five minutes after Claude's last question, even if you close the window). Turning off the switch cuts the access immediately.

The complete list of tools, those that only look first:

<!-- AUTO:mcp-tools-guide -->
| Type | Tool | What it does |
| --- | --- | --- |
| read | `available_savings` | Balances of the open accounts grouped by availability: immediate (savings available at once, with its total), locked, invested, daily (current accounts, apart), and the list of accounts whose availability is not filled in (unspecified_accounts), to be pointed out to the user. |
| read | `category_usage` | Counts what uses a category (category_id): transactions, split parts (splits), rules, description memories (memories), pending suggestions (suggestions), sub-categories (children) and transactions written by the Loans module (loan_operations, which forbid merging and deletion). |
| read | `check_data` | Checks data quality: uncategorised transactions per account (except accounts marked exclude_from_uncategorised and closed accounts), pending category suggestions, probable unconfirmed transfers, accounts without availability (except accounts tracked separately), split transactions whose sum of parts differs from the amount, split parts without a category (split_parts_without_category), references to a row that has disappeared (orphan_references), Card accounts with a positive balance after their settlement (positive_cards: a missing purchase or one settlement too many), and date of the last import per account. |
| read | `get_dashboard` | Reads the dashboard (Summary tab): its blocks in reading order. |
| read | `get_loan` | One loan (loan_id, see list_loans): its terms (loan), its state (status, as in list_loans) and its repayment schedule (installments: number, due_date, payment without insurance, principal, interest, insurance, remaining). |
| read | `get_portfolio` | Securities held in an account (account_id), today or at a past date (as_of, YYYY-MM-DD): for each line the security (id, name, ISIN, kind, symbol), quantity, price and price_date (last known price), value, cost (amount invested, null if unknown), gain, income (dividends), plus_value, rt_total, rt_annual; then cash (cash of the account), total, the totals and groups (subtotals by kind of security, sold securities excluded). |
| read | `get_review` | Review of a period (Review view of the Reports tab): use it for "review my year" or "why did my net worth change". date_from and date_to: day included, format YYYY-MM-DD (an end date in the future is brought back to today). tracked: without (default, the user's net worth), with (with the accounts tracked separately) or only; person_ids: the accounts of these people. |
| read | `get_transaction_splits` | Reads the split of a transaction (transaction_id): its parts, each with its category (category_id, category_path), its signed amount and its memo. search_transactions flags a split transaction with is_split. |
| read | `import_analyze` | Analyses a statement file (.qif, .ofx or .csv, 10 MB at most) located on this PC (file_path: absolute path) for the account account_id, without importing anything. |
| read | `list_accounts` | Lists all the accounts: id, name, type, institution, currency, owner (owner_name, null if none), availability (daily, immediate, locked, invested, debt or null if not filled in), account closed or not (is_closed), account tracked separately or not (tracked_separately: joint or child's account, outside the user's net worth) and current balance (balance, rounded to 2 decimals). |
| read | `list_categories` | Returns the category tree: each category has id, name, kind (depense = expense, revenu = income or transfert = transfer), report_group, color (#rrggbb or null), is_archived and children (its sub-categories). |
| read | `list_loans` | Lists the loans tracked in the Loans tab with their state: loan_id, account_id (the Loan account), name, kind, remaining (capital still owed), remaining_share (the user's share), principal, paid_ratio, interest_paid, interest_remaining, insurance_paid, total_cost, end_date, next_installment (number, due_date, amount monthly payment + insurance), installment_gap and checks (differences between the schedule and the linked payments: missing, amount, date). |
| read | `list_pending_suggestions` | Lists the pending category suggestions, with the transaction concerned, the suggested category and the reason. |
| read | `list_persons` | Lists the people (account owners): id, name, colour. |
| read | `list_portfolio_accounts` | Lists the accounts whose securities are tracked in the Investments tab: account_id, account_name, is_closed, cash, total (cash + value of the securities), instrument_count, plus_value, rt_total and rt_annual (fractions, 0.15 = 15 %) and last_date (last statement or price). |
| read | `list_portfolio_gains` | What made the value of the securities go up or down, from the most recent to the oldest: this is the Changes view of the Investments tab, and the detail of the "Gains on securities" and "Losses on securities" rows of the reports. |
| read | `list_portfolio_operations` | Securities journal of an account (account_id), from the most recent to the oldest: id, date, kind (buy, sell, statement), instrument_id and instrument_name, quantity, unit_price, fees, cost, note. |
| read | `list_rules` | Lists the automatic categorisation rules (active, disabled or proposed): id, name, conditions_text (conditions in plain words, written in French, for example "Libelle contient TESLA et Memo contient ABONNEMENT", that is, description contains TESLA and memo contains ABONNEMENT), category_path (path of the category), status (active, disabled or proposed), source (user or claude), match_count (number of existing transactions that the rule recognises, on its own), note, direction, amount_min, amount_max, scope_account_id and priority; problem, present only for a rule that is never applied (regex pattern too costly). |
| read | `list_saved_reports` | Lists the saved reports (favourites of the Reports tab): id, name, config (parameters of the pivot table), on_dashboard (true if a dashboard block shows it). |
| read | `list_securities` | Lists all the recorded securities: id, name, isin, kind (action = share, etf, fonds = fund, obligation = bond, fonds_euros = euro fund, autre = other), symbol (Yahoo trading venue), quoted_in_percent, accounts (accounts that use it), operation_count, income_count, price_count and deletable. |
| read | `list_security_prices` | Recorded prices of a security (instrument_id), from the most recent to the oldest: date, price, source (manual = entered, yahoo = read online, money = taken from Money). |
| read | `list_subscriptions` | Regular payments of the Subscriptions tab (subscriptions, bills, insurance, loans, types added by the user), calculated from the transactions. items: those the user tracks (names: other names remembered, near: similar transactions when a payment is missing); proposals: those NovaCompte has found and that wait for a choice (id null); ended: cancelled; dismissed: set aside. |
| read | `list_unrecognized_payees` | Lists the (normalised) descriptions of the uncategorised transactions, grouped: normalized_payee, count, total, last_date and sample_transaction_id, from the most frequent to the least frequent. limit (50 by default) caps the number of groups. |
| read | `list_watchlist` | Watchlist of the Markets tab (read only): the followed stocks in the user's order, each with symbol, name, exchange, currency and its price of the day read on Yahoo (quote: price, change_pct in %, fetched_at in epoch seconds), or error and error_kind (unknown = unknown or delisted symbol, unavailable = no connection). |
| read | `month_status` | Review of a month (month in YYYY-MM format, current month by default), linked transfers excluded: income, expenses, set aside (income minus expenses), savings rate, transfers of the month to the savings accounts, top expense categories and comparison with the previous month. |
| read | `preview_rule` | Simulates a rule without saving anything. |
| read | `propose_loan_payments` | Summary of the payments of a loan (loan_id), before and since the start of its tracking, on all accounts (the account that pays may have changed). |
| read | `read_help` | Reads a NovaCompte help document in Markdown: doc_id among demarrage, guide-utilisateur, architecture, developpeur. |
| read | `rule_conflicts` | Lists the transactions recognised by several active rules with different categories: transaction_id, date, description, amount, the rules in conflict (id and category_path) and winner_rule_id, the rule that wins. |
| read | `run_pivot` | Runs a pivot table report, either saved (saved_report_id), or described by params. params (parameters of a pivot table report, all optional): period (current_month, previous_month, current_quarter, previous_quarter, year = current year, previous_year, last_12_months, all, custom with date_from and date_to in YYYY-MM-DD format); rows = the rows (category_tree = categories and sub-categories, category, subcategory, report_group, account, person, account_type = type of the account, availability = availability of the account, payee); columns (none, month, quarter, year, account, person, account_type, availability); compare (none, previous_period, previous_year); direction (all, expense, income); filters account_ids, person_ids, category_ids, exclude_category_ids (lists of ids, a parent category covers its sub-categories), account_types (list of account types as list_accounts gives them: courant, epargne, carte, especes, titres...) and availabilities (list among daily, immediate, locked, invested, debt, and none for accounts without availability): these account filters combine with each other; text (payee or memo), amount_min, amount_max; exclude_transfers (true by default: leaves out transfers between accounts and amounts filed in a category of the transfer type); include_closed_accounts (true by default); small_threshold_pct (1 by default: the rows that weigh less than this percentage of the total of their section are grouped in the "Small amounts" row, the smallest first, as long as this row itself stays under this percentage; 0 to group nothing); include_securities_gains (false by default: adds the "Gains on securities" and "Losses on securities" rows, calculated from the prices of the securities, without regard to the category filters; these are not transactions); include_loan_principal (false by default: adds to the expenses the "Capital repaid" row under the loans category, for the monthly payments paid from an account of the report; interest and insurance then follow the paying account and are counted only once; no effect if exclude_transfers is false). |
| read | `run_report` | Runs the application's report for the questions that the other tools do not cover. period: current_month, previous_month, year or custom (custom requires date_from and date_to in YYYY-MM-DD format). group_by: category, subcategory, report_group, month, account or person. scope: all, account or person (account and person require scope_id). exclude_transfers is true by default: it leaves out transfers between accounts and amounts filed in a category of the transfer type. |
| read | `run_sankey` | Calculates the Sankey diagram (money flow) of a saved report (saved_report_id) or of params (same parameters as run_pivot; rows, columns and compare are ignored, transfers are always excluded from the categories). direction: expense (Expenses to categories to sub-categories), income (sub-categories to categories to Income) or flow (income categories to Total to expense categories, Savings and the rest; requires direction = all in the report). depth: 1 (categories) or 2 (with sub-categories). |
| read | `search_help` | Searches the NovaCompte documentation (getting started, user guide, architecture, developer documentation). |
| read | `search_loan_payment` | Searches by hand for the payment of an instalment (loan_id, installment_number) that propose_loan_payments did not find: debits of any amount, on all non-Loan accounts, within days days (45 by default) of the instalment, from the nearest to the furthest (transaction_id, account_id, date, amount, payee, category_path, reasons). |
| read | `search_transactions` | Searches transactions across all accounts. |
| write | `add_dashboard_block` | Adds a block to the dashboard: a saved report (saved_report_id, to be created first with save_report) or a missing built-in block (builtin_key). display: table, bars, line and area (require time columns month, quarter or year), donut, kpi (key figure) or sankey (requires rows = category_tree). width: third, half or full (one third, half or the whole width). section: the part of the report drawn by a chart, expense (default) or income, balance for kpi only, and both for bars and line only (bars: income above zero, expenses below, balance as a line; line: curves of income, expenses and balance, filled in green above zero and in red below). |
| write | `add_portfolio_operation` | Adds a movement to the securities journal of an account tracked in Investments (account_id, instrument_id, date YYYY-MM-DD). kind: buy (purchase: the number of units goes up, the cash of the account goes down by quantity x unit_price + fees), sell (sale: the units go down, the cash goes up by quantity x unit_price - fees) or statement (statement: sets the number of units held at this date without touching the cash, with cost = optional total cost, for fees taken in units, free units, an employer contribution or a starting position). |
| write | `archive_category` | Archives a category (is_archived=True, by default) or unarchives it (is_archived=False). |
| write | `assign_transfer` | Turns a transaction into a transfer to another account (transaction_id, target_account_id). |
| write | `create_account` | Creates an account. name, type and opening_date (YYYY-MM-DD) are compulsory. type: courant (current account), carte (card), especes (cash) (daily), epargne = livret (passbook savings account) (immediate), epargne_bloquee = PEL, CEL, CAT (French locked savings) (locked), assurance_vie (life insurance) (invested), pea (French share savings plan) (invested), per (French retirement savings plan) (locked), pee = employee savings (locked), titres = securities account (invested); a loan account is created with its loan (create_loan). |
| write | `create_backup` | Creates at once a complete backup of the database, with a name (name, compulsory, 60 characters at most) that says what it is for, for example "before deleting Boursorama duplicates". |
| write | `create_category` | Creates a category. name and kind (depense, revenu or transfert) are compulsory; parent_id makes it a sub-category (2 levels at most, same kind as the parent, name unique among its siblings); report_group and color (in #rrggbb format, e.g. #3366ff) are optional. |
| write | `create_loan` | Creates a loan from a contract or a screenshot that Claude has read: name, kind (immobilier = property, consommation = consumer, vehicule = vehicle, autre = other), principal (amount borrowed), nominal_rate, first_due_date, term_months (term in months). nominal_rate is the annual nominal rate of the contract in % (4.6 for 4.6 %), not the APR (apr, optional, is the APR for information). installment is the monthly payment without insurance; if absent, it is calculated from the capital, the rate and the term. insurance_monthly is the monthly insurance, on top of the monthly payment. share is the insured share (1 = the whole loan belongs to the user, 0.5 = half). first_due_date is the date of the first instalment. |
| write | `create_person` | Creates a person (possible account owner): name compulsory, color optional (e.g. #3366ff). |
| write | `create_security` | Adds a security to the list of securities (before a first purchase): name, kind (action, etf, fonds, obligation, fonds_euros, autre; autre by default), isin optional (refused if it is already that of another security), symbol optional (Yahoo symbol of the trading venue, for example CW8.PA), quoted_in_percent for a bond quoted in % of the nominal value. |
| write | `create_transaction` | Creates a transaction entered by hand on an open account (account_id, date YYYY-MM-DD, signed amount: negative for an expense, payee = description), with optional category_id and memo, and instrument_id to attach a dividend or fees to a security. |
| write | `delete_category` | Permanently deletes a category (category_id) that nothing uses any more: no transaction, split part, rule or sub-category, for example a parent emptied by merges. |
| write | `delete_portfolio_operations` | Permanently deletes movements from the securities journal (operation_ids, 100 at most). |
| write | `delete_rule` | Permanently deletes a rule (rule_id). |
| write | `delete_saved_report` | Deletes a saved report. |
| write | `delete_transactions` | Permanently deletes transactions (transaction_ids, 100 at most per call), for example duplicates created by an import. |
| write | `disable_rule` | Disables a rule (rule_id): it no longer categorises imports, and the transactions it has already categorised keep their category. reason (compulsory) is the comment added, with the date, to the note of the rule, so that the user knows later why. |
| write | `flag_transaction` | Sets or removes the "!" marker of a transaction (transaction_id): a reminder to keep it aside when the user has a doubt (unknown purchase, possible error, someone to ask). flagged=True (by default) marks it, with an optional short note (note, 200 characters at most); flagged=False removes the marker and its note. |
| write | `import_commit` | Definitively imports a file analysed by import_analyze (token returned by the analysis). |
| write | `link_loan_payments` | Links bank payments to a loan (loan_id), after the user's agreement on the exact list. |
| write | `link_subscription_transactions` | Links transactions to a tracked payment, or unlinks them (attached false), at the user's request. |
| write | `merge_category` | Merges a category (source_id) into another (target_id): transactions, split parts, rules, description memories (counters added together) and suggestions move to the target, without marking the transactions "manual category", then the source is deleted. |
| write | `propose_categories` | Suggests a category for transactions (suggestions: list of {transaction_id, category_id, reason}, 500 rows at most per call; reason, optional, explains the choice). |
| write | `propose_rule` | Proposes a categorisation rule. |
| write | `recalibrate_loan` | Aligns a loan (loan_id) with the capital still owed given by the bank at a date (date YYYY-MM-DD, neither in the future nor before the opening of the Loan account; remaining = capital still owed that day). |
| write | `remove_dashboard_block` | Removes a block from the dashboard (block_id). |
| write | `save_portfolio_statement` | Records an account statement in one go (account_id, date YYYY-MM-DD, lines = list of {instrument_id, quantity, price, cost}): for each security, the number of units held that day, its price and the total cost, each one optional (absent = unchanged). |
| write | `save_report` | Saves a pivot table report: creates it (name and params), or replaces the name and parameters of the report saved_report_id if it is given. params (parameters of a pivot table report, all optional): period (current_month, previous_month, current_quarter, previous_quarter, year = current year, previous_year, last_12_months, all, custom with date_from and date_to in YYYY-MM-DD format); rows = the rows (category_tree = categories and sub-categories, category, subcategory, report_group, account, person, account_type = type of the account, availability = availability of the account, payee); columns (none, month, quarter, year, account, person, account_type, availability); compare (none, previous_period, previous_year); direction (all, expense, income); filters account_ids, person_ids, category_ids, exclude_category_ids (lists of ids, a parent category covers its sub-categories), account_types (list of account types as list_accounts gives them: courant, epargne, carte, especes, titres...) and availabilities (list among daily, immediate, locked, invested, debt, and none for accounts without availability): these account filters combine with each other; text (payee or memo), amount_min, amount_max; exclude_transfers (true by default: leaves out transfers between accounts and amounts filed in a category of the transfer type); include_closed_accounts (true by default); small_threshold_pct (1 by default: the rows that weigh less than this percentage of the total of their section are grouped in the "Small amounts" row, the smallest first, as long as this row itself stays under this percentage; 0 to group nothing); include_securities_gains (false by default: adds the "Gains on securities" and "Losses on securities" rows, calculated from the prices of the securities, without regard to the category filters; these are not transactions); include_loan_principal (false by default: adds to the expenses the "Capital repaid" row under the loans category, for the monthly payments paid from an account of the report; interest and insurance then follow the paying account and are counted only once; no effect if exclude_transfers is false). |
| write | `set_loan_schedule` | Replaces the repayment schedule of a loan (loan_id) with the bank's one, read from a PDF or a screenshot: rows = list of rows. |
| write | `set_security_prices` | Records the price of several securities at a date (date YYYY-MM-DD, never in the future; prices = list of {instrument_id, price}), like "Refresh all the prices". |
| write | `track_subscription` | Tracks (status active) or sets aside (status dismissed) a regular payment, at the user's request. |
| write | `unlink_loan_payment` | Unlinks a payment from a loan (loan_id): transaction_id is the bank debit or its counterpart on the Loan account, or an instalment declared paid elsewhere or with no statement (deleted). |
| write | `update_account` | Changes an account (account_id). |
| write | `update_category` | Changes or moves a category (category_id). |
| write | `update_dashboard_block` | Changes a dashboard block (block_id, see get_dashboard): only the parameters given change. display: table, bars, line and area (require time columns month, quarter or year), donut, kpi (key figure) or sankey (requires rows = category_tree). width: third, half or full (one third, half or the whole width). section: the part of the report drawn by a chart, expense (default) or income, balance for kpi only, and both for bars and line only (bars: income above zero, expenses below, balance as a line; line: curves of income, expenses and balance, filled in green above zero and in red below). |
| write | `update_loan` | Changes a loan (loan_id): only the fields given change (same fields as create_loan, all optional). nominal_rate is the annual nominal rate of the contract in % (4.6 for 4.6 %), not the APR (apr, optional, is the APR for information). installment is the monthly payment without insurance; if absent, it is calculated from the capital, the rate and the term. insurance_monthly is the monthly insurance, on top of the monthly payment. share is the insured share (1 = the whole loan belongs to the user, 0.5 = half). first_due_date is the date of the first instalment. |
| write | `update_person` | Changes a person (person_id). |
| write | `update_portfolio_operation` | Replaces a movement of the securities journal (operation_id, see list_portfolio_operations): all its fields are rewritten, the movement stays in its account. kind: buy (purchase: the number of units goes up, the cash of the account goes down by quantity x unit_price + fees), sell (sale: the units go down, the cash goes up by quantity x unit_price - fees) or statement (statement: sets the number of units held at this date without touching the cash, with cost = optional total cost, for fees taken in units, free units, an employer contribution or a starting position). |
| write | `update_rule` | Changes an existing rule (rule_id), for example to make it target another category while you tidy up the categories. |
| write | `update_security` | Changes an existing security (instrument_id, see list_securities): only the fields given change (name, kind, isin, symbol, quoted_in_percent). |
| write | `update_subscription` | Changes a tracked payment (subscription_id, see list_subscriptions), at the user's request; an omitted parameter does not change: name, kind (one of kinds, or a new type name), rhythm, note (empty text = erase), status (active, ended = cancelled, dismissed = set aside), ended_on (cancellation date, YYYY-MM-DD, today by default; a payment taken after this date raises an alert), seen (true = alerts seen, they disappear). |
| write | `update_transaction` | Directly corrects the category and/or the memo of a transaction (transaction_id), to be used only at the user's explicit request: for a simple suggestion, prefer propose_categories. category_id: new category (not archived); clear_category=True removes the category (never with category_id). memo: new memo, an empty string erases it; if absent, the memo does not change. |
| write | `update_transaction_amounts` | Corrects the amount of one or more transactions (corrections: list of {transaction_id, amount}, 100 at most per call), for example lost cents or a wrongly entered amount. |
| write | `update_transaction_splits` | Replaces the split of a transaction (transaction_id): splits is the COMPLETE list of the new parts ({category_id, amount, memo optional}), two at least. |
<!-- /AUTO:mcp-tools-guide -->

### Backup and restore

In the second part of the Settings tab:

- "Back up now" creates a copy of all your data in the `backups` folder.
- "Export the database" makes a backup and then downloads it: your browser saves it in its downloads folder, or asks you where to put it. For a file that holds everything and opens again with your password, prefer the [full export](#full-export). The file from "Export the database" is encrypted like the database: on its own, it only opens with your recovery key (see [Security and password](#security-and-password)). Still store it like a bank statement.
- Under the title of the section, NovaCompte says where the database file and the backups folder are on the computer that runs the application. A click on a path selects it in full, to copy it.
- The "Name (optional)" field next to these two buttons gives a name to the backup they create (for example "before Boursorama import").
- The pencil of a line gives a name to an existing backup, changes it, or removes it (field left empty): Enter confirms, Escape cancels. The name is part of the file name (`newmoney_<date>__<nom>.db`): it stays attached to the file when you download it and store it elsewhere, and it reappears if you put this file back in the `backups` folder. The characters that Windows refuses in a file name (`/ \ : * ? " < > |`) are replaced by a hyphen, and the name is limited to 60 characters.
- The download arrow of a line saves that particular backup.
- The list shows the existing backups, the most recent first, with their name (or, failing that, the file name), their date and their size. The "Restore" button of a line replaces all the current data with that of this backup.
- "Restore from this file" does the same with a `.db` file that you choose.
- **Clean up**: automatic backups (without a name, made at start-up, before an import...) pile up. Above the list, NovaCompte says how many there are and the space they take. Choose how many to keep (10 by default, the number is remembered), then "Clean up": a window announces how many backups will be deleted and the space freed, and nothing is deleted without your agreement. The most recent are kept, and **named backups are never deleted**: give a backup a name to keep it. Deletion is permanent.

Each restore asks for confirmation. Before restoring, NovaCompte automatically backs up the current state: a mistake can always be put right. A backup encrypted with a key other than that of your database is refused, as is a backup made by a more recent version of NovaCompte (see [Database from a newer version](#database-from-a-more-recent-version)). Once the restore has succeeded, **NovaCompte restarts by itself** to load the restored data: a "Restore succeeded" message announces it, the page reloads by itself after a few seconds and asks for your password. You have nothing to do. From the source code (`start.bat`), NovaCompte stops instead: start `start.bat` again, then reload the page.

#### Full export

The "Full export" card creates **a single file** `NovaCompte-export-<date>.zip` that holds everything needed to get your data back:

- the whole database: accounts, transactions, people, categories, rules, saved views, dashboard and settings (theme, density, collapsed menu or not, number of transactions per page, "dashboard reports" box, lock delay, Claude token);
- the key file: the export opens again with **the password you had at the time of the export**, with no recovery key, on this PC or on another;
- the import files you choose: say how many of the most recent to keep (0 for none; the total is shown alongside).

The backups of the `backups` folder are not included: the export is itself a backup. No copy stays in the `backups` folder after the export: store the `.zip` file safely. The file is encrypted like the database: without the password, nobody can read it.

**Restore a full export**, in the same card: choose the file, enter the password of the export, then "Restore this export". NovaCompte first checks the file and the password: if there is a problem (not an export, wrong password, damaged file, export from a more recent version), it says so and touches nothing. Otherwise it backs up the current database and key file in `backups`, replaces your data with that of the export, adds the missing import files (those already there are kept), then restarts. **After the restore, it is the password of the export that opens NovaCompte.**

On a new installation, or in an empty folder opened from Settings > Security, the first launch wizard also offers "Restore a full export" (see [First launch](#first-start)).

**Demonstration database**: the file `NovaCompte-demo.zip` is a full export of an invented household (Camille and Julien, 9 accounts including a PEA, a life insurance and a PER (French retirement savings plan) with their securities, about 375,000 € of assets, two loans, two years of transactions up to the day the file was made, rules, reports, dashboard and watchlist of the Markets tab). Its password is `demo`. To explore it without touching your data, open an empty folder from Settings > Security > "Open another folder", restore this file there with the first launch wizard, then go back to your folder through the list of recent folders. A few recent rows are left to file, one is marked "!" and two transfers are waiting to be confirmed, so that every screen has something to show.

### About and version

The "About" section, at the bottom of the Settings tab, shows the installed version of NovaCompte (for example `v1.1.0`). It also appears in small print at the bottom of the menu. The section recalls the licence of the software (GNU AGPL version 3, without any warranty) and, when the public repository of the project is known, gives a "Source code" link.

- `MAJEUR.MINEUR.CORRECTIF` (major.minor.patch): the second digit goes up with new features, the third with fixes only.
- The `-dev` suffix indicates a version under development.
- The `docs/changelog.md` file, in the repository, details what each version added or fixed (it is not in the installer).
- The "Check for updates" button (shown when the public repository of the project is known) asks GitHub what the latest published version is and compares it with yours. Nothing other than the request itself is sent (no installed version, no data, no identifier); like any site, GitHub sees the internet address it comes from. If a newer version exists, a "See the version" link opens it in a new tab; in server mode, then remember to update the server image. With no connection, or if GitHub refuses the request, a message explains it and you can try again later.
- **Being told about a new version.** NovaCompte asks you once, in a banner at the top of the page. With "Yes, tell me", it asks GitHub itself for the number of the latest version, once a day at most. If it is newer than yours, "Version X.Y.Z available" appears at the bottom of the menu: click it to open its page. The announcement goes away once the update is installed. With no connection, there is no error message: NovaCompte tries again the next day.
- **Changing your mind**: the "Tell me when a new version is out" switch, under the button. Without your agreement, NovaCompte only contacts GitHub when you click "Check for updates". The answer and the search of the day belong to each account folder, and follow the database in an export or a backup. Trial versions (beta) are not announced.

## Using the help

The "Help" tab shows this guide and the other documents.

- The left column lists the documents and the table of contents of the open document.
- The search field finds the sections that contain all the words entered, with or without accents or capitals, including French words such as "cœur" or "œuvre". Click a result to open it. A diagram that cannot be drawn stays shown as text.
- In each tab, the help button (a question mark in a circle) next to the title opens directly the right page of this guide.

## Glossary

### Category

The classification of a transaction (Food, Salary...). A subcategory refines a category (Food > Restaurant).

### Loan

A borrowing tracked in the [Loans tab](#loans-tab). It has an account of type "Loan", with availability "Debts", whose negative balance is the capital still owed. The monthly payments arrive there as transfers; NovaCompte writes there the interest and the insurance of each instalment that has fallen due.

### Availability

How quickly the money of an account can be used:

- "Current account": everyday money;
- "Available savings": can be withdrawn at once (Livret A, a French savings book...);
- "Locked savings": locked for a time (PEL, a French home savings plan...);
- "Investments": invested (shares, life insurance...);
- "Debts": a Loan account, whose negative balance is the capital still owed; it never counts as savings.

### Duplicate

A transaction already present in NovaCompte. On import, it is recognised by its date, its amount and its description (or by the bank's identifier in OFX), and ignored. A **probable duplicate** has the same amount, a close date and a description that is similar without being identical: it is ignored too, unless you tick it in the preview.

### Report

A report: a table of amounts grouped by category, account, month, etc.

### Favourite

A report setting saved under a name, to run it again in one click. A favourite can feed a block of the dashboard (Dashboard tab).

### Classifier

The program that guesses a category from the words of the description, by learning from your transactions already filed. It works on your computer, without internet.

### Report group

A grouping of categories for reports (for example "Housing").

### Memo

A free note on a transaction, in addition to the description.

### Net worth

The sum of the balances of your accounts, excluding accounts tracked separately. A Loan account counts as negative in it, for the share of the loan.

### Ticking

The mark that shows that a transaction appears on the bank's statement. It is taken from QIF files on import and can be changed in the Transactions tab (see [Tick a transaction](#tick-a-transaction)).

### Reconciliation

The check of an account against a bank statement: the statement balance must equal the balance of the ticked transactions. Reconciled transactions are marked "R" (see [Bank reconciliation](#bank-reconciliation)).

### Rule

An instruction that automatically gives a category to the transactions that meet its conditions.

### Payee

The person or company of a transaction (the shop, the employer). To recognise the same payee from one transaction to another, NovaCompte compares a cleaned version of the description, without the prefixes added by the bank (CARTE, VIR, PRLV...) or the dates.

### Split

A transaction spread over several categories (see [Split a transaction](#split-a-transaction)).

### Transfer between accounts

A movement of money from one of your accounts to another. It appears twice (one outflow, one inflow); NovaCompte links the two so as not to count it as an expense. The transfers written in a Money file (`[Nom du compte]`, the account name) are linked automatically, provided the account has the same name in NovaCompte. You can also create them yourself with the "Transfers" group of the category list, see [Choose a transfer](#choose-a-transfer) in the Transactions tab. The other probable transfers are reported in the dashboard; confirming them in one click is still to come. An [account tracked separately](#account-tracked-separately) never enters the probable transfers.

## FAQ

### I imported the same statement twice, is that serious?

No. The transactions already present are recognised as duplicates and ignored. If the second file comes from another export, with descriptions written differently, they appear as "Probable duplicate" and are ignored too. If duplicates have already gone in, undo the import in the history of the Import tab.

### A transaction has no category after the import

This is normal the first time a payee appears. Choose the category in the Transactions tab: NovaCompte will then suggest it for this payee. If it is a movement to another of your accounts, choose "Transfer: <compte>" (the account name) instead: a transfer has no category and is not counted as uncategorised.

### The figures for the month seem wrong

Check two things: transactions without a category (dashboard alert), and transfers between your accounts that are not linked. An unlinked transfer to a savings book counts as an expense.

### I made a mistake, how do I go back?

For an import made by mistake, undo it from the history of the Import tab (see [Import history and undo](#import-history-and-undo)). Otherwise, restore a backup from the Settings tab. There is one before each import and at each start-up.

### Claude says that access is turned off

Tick "Let AI assistants access NovaCompte" in the Settings tab, and check that the application is running and unlocked. Claude also needs the access token of its client (see [AI assistants](#ai-assistants)): "No token" or "Invalid MCP token" means that you must create one, or paste the current one again. For Claude Desktop, paste the Claude Desktop token again in the extension (see [Claude Desktop](#claude-desktop)); for Claude Code, click "Connect Claude Code" (see [Claude Code (advanced mode)](#claude-code-advanced-mode)). If the NovaCompte tools have disappeared after an update of NovaCompte, open a new Claude conversation or session.

### I have forgotten my password

Use "Forgotten password?" on the lock screen with your recovery key (see [Forgotten password](#forgotten-password)). Without the recovery key, the data cannot be recovered.

### I do not see the NovaCompte icon near the clock

On a Mac, there is none: the icon is in the Dock.

Windows 11 puts new icons in the hidden area. Click the small arrow **^** to the left of the clock: the icon is there. Drag it to the taskbar to keep it visible. See [The window and the icon](#the-window-and-the-icon).

### I closed the window, is NovaCompte still running?

On a Mac, yes: the window is only hidden. A click on the Dock icon opens it again, Cmd+Q stops NovaCompte. On Windows:

Not necessarily: when you close the last window, it asks whether to quit or to minimise it near the clock. Once you have quit, start it again with its shortcut; when minimised, a click on its icon opens the window again. See [Close the window: quit or minimise](#closing-the-window-quit-or-minimise).

### NovaCompte says that the data folder cannot be found

The disk or the network share that holds your folder is not connected. Plug it back in, then click "Try again". NovaCompte never creates an empty database in its place: your data is intact. If the folder has moved for good, click "Choose another folder" and give the new location (a database found there is taken as it is), or open another folder from the list, offered under the buttons. In Settings, a folder of the list whose disk is missing is marked "Not found": "Locate" gives it its new location (see [Locate a moved folder](#locate-a-moved-folder)).

### Claude is refused after a change of folder

After opening another folder, Claude may be refused. The two usual causes, in order:

1. **The folder is locked**: "NovaCompte is locked: unlock the application (folder "<nom>")". Each change of folder restarts NovaCompte, and so locks it. Enter the password of this folder.
2. **Claude is not turned on in this folder**: it is turned on folder by folder. In the Settings of this folder, tick "Let AI assistants access NovaCompte" (see [Claude and account folders](#claude-and-the-account-folders)). A folder created since the update starts turned off.

The name of the folder is in the refusal message, so that you can check that Claude is talking about the open folder. If the NovaCompte tools have disappeared from the conversation, open a new one: NovaCompte has restarted. An "Invalid MCP token" or "No token" message means that a token has been replaced or deleted: it is so for all folders, paste the current token again (see [AI assistants](#ai-assistants)).

### The permanent deletion of a folder is refused

- **"This folder holds something else than NovaCompte files: ..."**: the folder holds items that NovaCompte did not create (the message names the first ten). Move or delete them yourself, then start again, or simply remove the folder from the list and erase it in Explorer. Nothing was deleted.
- **A link or a junction in the folder**: refused in the same way. NovaCompte never follows a link during a deletion.
- **"This folder and the folder "<nom>" are the same folder on the disk, or one is inside the other: nothing was deleted."**: the folder overlaps another folder of the list. Remove the other folder from the list, or store the two in separate places, then start again.
- **"Deletion not complete: these items of the folder ... could not be deleted"**: a file is held open by another program (a PDF reader, Explorer, a synchronisation tool). What could be erased already is, database and key file included: the folder no longer opens. It stays in the list and NovaCompte stays locked: open another folder with "Change folder", remove this one from the list, close the program and erase the rest in Explorer.
- **"The database ... is still used by NovaCompte or another program: nothing was deleted."** or **"Another action is in progress: try again in a moment"**: an operation was still using the database, nothing was deleted. NovaCompte may have locked itself in the meantime: if the password screen comes back, unlock the folder, then try again a little later.
- **"Folder not found: ... Nothing was deleted and it stays in the list."**: the disk of the folder was disconnected during the deletion, or, for a folder that is not open, it is no longer at its location (disk disconnected, folder renamed or moved). Plug the disk back in then start again, use "Locate", or remove it from the list.
- **"The password of this folder cannot be checked: its key file is missing or unreadable."**: this folder, which is not open, holds data (database, backups, imported files) without a usable key file, or could not be read. Nothing was deleted: use "Remove from the list", then delete the folder yourself in Explorer.
- **"Current password incorrect"** or a countdown: it is the password of the folder you are deleting that is asked for (not that of the open folder, if you are deleting another folder). It is checked as for a change of password, with the same delays between two attempts.

### How do I change the automatic categorisation rules?

In the Rules tab (see [Rules tab](#rules-tab)). NovaCompte also learns from your category choices (see [Edit a transaction](#edit-a-transaction)).
