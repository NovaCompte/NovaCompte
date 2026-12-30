# NovaCompte

[Français](README.md) | **English**

<p align="center">
  <img src="site/assets/favicon.svg" alt="" width="72" height="72">
</p>

<p align="center">
  <strong>Your personal accounts, at home.</strong><br>
  Free and open source software for Windows, which takes over from Microsoft Money.
</p>

<p align="center">
  <a href="https://github.com/novacompte/novacompte/releases/latest"><strong>Download</strong></a>
  &nbsp;·&nbsp;
  <a href="https://novacompte.github.io/NovaCompte/en/">See the presentation and the video</a>
  &nbsp;·&nbsp;
  <a href="docs/en/guide-utilisateur.md">User guide</a>
  &nbsp;·&nbsp;
  <a href="docs/en/demarrage.md">Get started</a>
  &nbsp;·&nbsp;
  <a href="docs/changelog.md">Changelog (in French)</a>
  &nbsp;·&nbsp;
  <a href="https://buymeacoffee.com/malotru2830"><strong>Support the project</strong></a>
</p>

![The NovaCompte dashboard: total net worth, tasks to do, balance over twelve months, categories of the month and balances by account, on made-up accounts.](site/en/captures/tableau-de-bord.png)

NovaCompte is for keeping your accounts: knowing where the money goes, following your net worth, preparing your decisions. It installs on your computer, or on your own server so that you can reach your accounts from your other devices. Your data stays there, in a database encrypted with your password. There is no sign-up, no subscription and no advertising.

NovaCompte has no link with Microsoft. The name Microsoft Money is only used to say where your data can come from.

## What NovaCompte does

| | |
| --- | --- |
| **Accounts and transactions** | Several accounts and several people, transfers between your accounts recognised, ticking against the bank statement. |
| **Connection to your bank** (beta) | NovaCompte reads your transactions directly at your bank, read-only: no more files to download. |
| **Statement import** | OFX, QIF and CSV files from your bank, always with a preview before validation. |
| **Categories and rules** | Categories are suggested from your habits and your rules. You keep control of every suggestion. |
| **Reports** | Pivot tables, charts and the history of your net worth, over the period of your choice. |
| **Review to print** (3.5.0 beta) | Your year on a few pages or as a PDF: what you kept and where it went, why your net worth changed, how many months your savings cover, and your securities from best to weakest. |
| **Investments** | Securities of your PEA (French share savings plans), life insurance and securities accounts, with their prices, gains and returns. |
| **Subscriptions** | Your regular payments found in the transactions, their cost per year, and an alert when a price goes up. |
| **Loans** (beta) | Loans with their repayment schedule, checked against the direct debits of the bank. |
| **AI assistant, if you want one** | An MCP server is built in, off at first. Once it is on, Claude or another assistant answers your questions, analyses your spending and spots problems (transactions without a category, duplicates, transfers to confirm). At your request, it corrects and sorts your transactions and categories, prepares and updates the automatic sorting rules, and builds your reports. |

![The list of transactions of a joint account, with date, description, category, amount and balance.](site/en/captures/operations.png)

![The investment accounts with their securities, cash, total value, gain and returns.](site/en/captures/placements.png)

![The first page of a yearly review: the highlights, the key figures, and where the money kept went.](site/en/captures/bilan.png)

All the pictures show made-up accounts.

## Coming from Microsoft Money?

NovaCompte reads your Money file (`.mny`) directly, with its password. It takes over your accounts, categories, transactions, splits, transfers, ticks and securities. At the end, it shows the balance of each account, so that you can compare it with Money.

Your Money file is not changed. The steps are in the [user guide](docs/en/guide-utilisateur.md#bring-over-your-microsoft-money-history).

## Your data stays at home

Your accounts are in a folder of your choice, on your machine, in a database encrypted with your password. The author of the software receives nothing: neither your data nor any usage tracking.

NovaCompte connects to the internet only for the following features, and only if you use them:

| Feature | What is sent | To |
| --- | --- | --- |
| Markets tab, investment prices | The symbols or ISIN codes of your securities, the text you search for. Never your quantities or your amounts. | Yahoo Finance |
| Bank connection | Your read requests, with your own Enable Banking account | Enable Banking, then your bank |
| Check for updates, when you click, or once a day if you agreed to be told | Nothing but the request | GitHub |

**Beware, if you connect an online AI assistant, your data leaves your home**: it sends what it reads in your accounts to its publisher. This connection is off at first. A model installed on your computer keeps your data at home.

**You are the only keeper of your data.** Nobody can find your password or your recovery key, and nobody but you has a copy of your accounts. Make backups on another disk.

## Install

1. Download `NovaCompte-Setup-<version>.exe` from the [releases page](https://github.com/novacompte/novacompte/releases/latest).
2. Double-click it. No administrator right is asked, and there is nothing else to install.
3. On first start, choose where to keep your data, then your password. NovaCompte gives you a recovery key: print it and keep it away from the computer.

The software is not signed yet. The first time you open the installer, Windows may show "Windows protected your PC": click "More info", then "Run anyway".

| You want to | File |
| --- | --- |
| Install NovaCompte on a Windows PC (recommended) | `NovaCompte-Setup-<version>.exe` |
| Run it from a folder, without installing it | `NovaCompte-<version>.zip` |
| Install it on a server or a NAS at home, with Docker | [The Docker procedure](docs/en/installation-web.md): nothing to download here |
| The same, building the program yourself | `NovaCompte-Web-<version>.zip` |

To update, run the new installer over the old one: your data stays. The [getting started document](docs/en/demarrage.md) details the installation, the data folder, the backups and how to run from the source code.

## How this software is made

NovaCompte is designed, directed and tried every day by a former Microsoft Money user, on their own accounts. This person does not program: the code is written by Claude, an AI assistant from Anthropic. More than 3,700 automated tests check the calculations and the imports, and each version passes them all before it is published.

No professional has done a security audit. Reviews are welcome: the code is there for that, and [SECURITY.md](SECURITY.md) says how to report a flaw.

## Known limits

- NovaCompte runs on 64-bit Windows, or on a server with Docker. A version for Macs with an Apple chip (macOS 14 or later) is in beta. There is no version for phones.
- The interface is in French or in English: choose the language on the first screen or in Settings. French is the default.
- The bank connection and the Loans tab are in beta: check their results. The bank connection requires you to create your own free access at Enable Banking.
- The installer is not signed: Windows shows a warning the first time you open it.

## Documentation

The documentation can also be read in the software, in the Help tab, with a search.

- [Get started with NovaCompte](docs/en/demarrage.md): install, start, protect and back up your data.
- [User guide](docs/en/guide-utilisateur.md): use the software, tab by tab, with glossary and FAQ.
- [Architecture](docs/architecture.md) (in French): technical overview, data model, API, MCP server.
- [Developer documentation](docs/developpeur.md) (in French): detailed operation, conventions and recipes to evolve the code.

## Take part and support

Bug reports and ideas are welcome, in the [Issues](https://github.com/novacompte/novacompte/issues) tab. Code contributions are not accepted for the moment.

NovaCompte is free and will stay free. If you want to encourage its volunteer author, you can buy them a coffee:

**[Support the project on Buy Me a Coffee](https://buymeacoffee.com/malotru2830)**

Nothing obliges you to, and a donation gives no right to anything more.

## Licence

Copyright (C) 2026 NovaCompte.

NovaCompte is free software, under the GNU AGPL licence version 3 (`AGPL-3.0-only`, full text in the `LICENSE` file). It is provided **without any warranty**: you remain solely responsible for your data and its backups. The components of other authors and their licences are listed in `packaging/licenses/LICENCES-TIERCES.md` (`licenses` folder of the installed software).
