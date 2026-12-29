# Install NovaCompte as a web version

This procedure installs NovaCompte as a website, on a machine at home that stays switched on (PC, mini PC, NAS). You then open it in the browser of your devices: laptop, desktop computer, tablet. It is the same software as the Windows version, delivered with Docker instead of an installer.

Your data stays at home: it is encrypted with your password and does not leave the machine.

## Two ways to install

| Way | For whom | Update |
| --- | --- | --- |
| **The ready-to-use image** (recommended) | Everyone. A single file to get, `compose.yaml`; Docker downloads NovaCompte already built. | Two commands, or the button of your Docker tool. |
| **The package** `NovaCompte-Web-<version>.zip` | Those who prefer to build the program on their machine, from the sources. See [Build it yourself with the package](#build-it-yourself-with-the-package). | A new package with each version. |

Both give the same software and keep the data in the same place: you can switch from one to the other.

## What you need

- A machine with **Docker** and **Docker Compose** (version 2): Docker Desktop on Windows or macOS, Docker Engine on Linux or on a NAS. To check, in a terminal:

```
docker compose version
```

- Internet access on the day of installation, to download NovaCompte. After that, it works without internet (only online stock prices and the bank connection need it).
- A 64-bit processor: Intel, AMD, or 64-bit ARM (Raspberry Pi 4 or 5 with a 64-bit system, some NAS, recent Mac). Docker chooses the right image by itself.

## Install

1. Create a folder for NovaCompte, for example `C:\Docker\NovaCompte` or `/opt/novacompte`.
2. Save the file [compose.yaml](https://raw.githubusercontent.com/novacompte/novacompte/main/packaging/docker/compose.yaml) in it, under this exact name.
3. Open a terminal in this folder, then download and start NovaCompte:

```
docker compose up -d
```

   With Portainer or the Docker interface of a NAS, create a project (or a "stack") named `newmoney` instead and paste the content of `compose.yaml` into it.

4. Wait until the service is ready: the STATUS column must show `healthy`.

```
docker compose ps
```

5. Note the **installation token** in the log: look for the line "Jeton d'installation NovaCompte : ..." (NovaCompte installation token; the log is written in French).

```
docker compose logs newmoney
```

6. Open NovaCompte in a browser: `http://localhost:8000` on the machine itself, or `http://<IP address of the machine>:8000` from another device (for example `http://192.168.1.50:8000`).
7. The first start assistant asks for the token, then:
   - either you create a password (at least 12 characters), and NovaCompte shows your **recovery key**, only once. Print it or save it, and keep it away from the machine: without it, a forgotten password cannot be recovered;
   - or you take over your data from the Windows version with "Restore a full export" (see [Take over the data of the Windows version](#take-over-the-data-of-the-windows-version)).

The token stops another device on the network from creating the password in your place. It is used only once. If you lose it before you have created the password, restart the service (`docker compose restart`): the log gives a new one.

## Use NovaCompte from your devices

- On each device, open the address of the site and enter the password.
- In Edge, in the Apps menu, "Install this site as an app" creates a shortcut that opens in its own window.
- Locking is shared by all devices: locking from the tablet also locks the laptop. After a restart of the machine or of the service, NovaCompte stays locked until a device enters the password.
- The full help is in the application, in the Help tab. The section "Install NovaCompte on a server" of the user guide details the server mode.

Two precautions:

- **Stay on your home network.** Without a reverse proxy, the site answers in HTTP: the password travels unencrypted on the network. This is acceptable at home, not on the internet. Never open port 8000 on your router. For access from outside, use a VPN or an HTTPS reverse proxy (next section).
- **By IP address, not by name.** The IP address of the machine and `localhost` are accepted automatically. To use a name (for example `http://nas.local:8000`), declare it in `.env` (variable `NEWMONEY_ALLOWED_HOSTS`), otherwise NovaCompte answers "Address not allowed".

If another device gets no answer at all while `http://localhost:8000` works on the machine, check the firewall of the machine (port 8000).

## Optional settings: the .env file

Without a `.env` file, NovaCompte uses port 8000 and accepts only the IP address. To change a setting:

1. Save [.env.example](https://raw.githubusercontent.com/novacompte/novacompte/main/packaging/docker/.env.example) under the name `.env`, next to `compose.yaml` (in the package, the file is already there: copy it).
2. Remove the `#` in front of the line you want and adapt the value.
3. Apply:

```
docker compose up -d
```

| Variable | Role |
| --- | --- |
| `NEWMONEY_VERSION` | Version to use, with the ready-to-use image (the latest stable version by default). |
| `NEWMONEY_PORT` | Port of the machine on which NovaCompte answers (8000 by default). |
| `NEWMONEY_ALLOWED_HOSTS` | Names accepted in the address of the site, separated by commas. |
| `NEWMONEY_TRUSTED_PROXIES` | Exact IP address of the HTTPS reverse proxy. |

## HTTPS access through a reverse proxy

If you already have a reverse proxy (Nginx Proxy Manager, Caddy, Traefik...) with a certificate, put it in front of NovaCompte:

1. In the proxy, point the site name (for example `money.exemple.fr`) to `http://<IP address of the machine>:8000`. The proxy must pass on the `X-Forwarded-For` and `X-Forwarded-Proto` headers.
2. In `.env`, enter the site name and the exact IP address of the proxy (without `/24`):

```
NEWMONEY_ALLOWED_HOSTS=money.exemple.fr
NEWMONEY_TRUSTED_PROXIES=192.168.1.10
```

3. Apply with `docker compose up -d`.

Once the proxy address is entered, only the proxy can talk to NovaCompte: direct access through `http://<IP address>:8000` answers "Direct access refused". If the site answers this error through the proxy, the declared address is not the one NovaCompte sees: each access line of the log (`docker compose logs newmoney`) starts with the address that called, to copy into `NEWMONEY_TRUSTED_PROXIES`. Never put `127.0.0.1` there.

## Take over the data of the Windows version

Only once, through a full export:

1. In the Windows version, Settings tab, "Full export" card: create the file `NovaCompte-export-<date>.zip`. Then close NovaCompte on the PC.
2. On the first start of the web version, enter the token, then choose "Restore a full export": give the file and the password in use at the time of the export.
3. Compare the balances of a few accounts with those of the Windows version.
4. Rename the old data folder of the PC (for example by adding "- archive") so that you do not open it again out of habit: two databases that each change on their own side cannot be joined again. Do not delete it straight away.

A database from before version 2.0.0, not encrypted, must first be converted in the Windows version.

## Back up

The data is not in the folder of `compose.yaml`: it is in a Docker volume named `newmoney-data`, on the same machine. NovaCompte also keeps its automatic backups there. So they do not protect you from a disk failure.

- **The simplest**: from time to time, Settings tab, "Full export" card. The browser downloads a single file, encrypted with your password, to keep on another medium.
- **Copy of the volume**, with the service stopped so that the database is complete:

```
docker compose stop
docker compose cp newmoney:/data ./copie-data
docker compose start
```

The `copie-data` folder contains the database and its key file, both encrypted.

## Update

1. Make a full export (see above): an upgrade of the database by the new version cannot be undone.
2. In the folder of `compose.yaml`, download the latest version, then restart:

```
docker compose pull
docker compose up -d
```

3. Open the site again and enter the password. Your data is there: it is in the `newmoney-data` volume, which the update does not touch.

Portainer and most NAS do step 2 with a button (download the image again and redeploy). You still have to make the full export before, and enter the password after. For the same reason, avoid tools that update without asking anything.

To stay on a precise version, write its number in `.env`: `NEWMONEY_VERSION=3.4.0`. The published versions are on the [releases page](https://github.com/novacompte/novacompte/releases). Do not go back to a version older than the one that opened your data.

## Build it yourself with the package

The package `NovaCompte-Web-<version>.zip`, on the [releases page](https://github.com/novacompte/novacompte/releases), contains the sources of the program. Your machine builds NovaCompte instead of downloading it.

| File of the package | Role |
| --- | --- |
| `INSTALLATION.md` | This procedure. |
| `compose.yaml` | The description of the service for Docker. Nothing to change in it. |
| `.env.example` | The optional settings (port, site name, reverse proxy). |
| `app/` | The program and its `Dockerfile`. Nothing to change in it. |

1. Unzip the package, for example into `/opt/NovaCompte-Web-<version>`, and open a terminal in this folder.
2. Build and start. Allow a few minutes: Docker downloads Python, Java and the libraries (checked by fingerprint, for reading Microsoft Money files).

```
docker compose up -d --build
```

3. Continue at step 4 of [Install](#install).

To update: make a full export, unzip the new package next to the old one, copy your `.env` file into it if you had one, then run the same command in the new folder.

**Switch from the package to the ready-to-use image**: make a full export, then replace the `compose.yaml` of the package with [that of the image](https://raw.githubusercontent.com/novacompte/novacompte/main/packaging/docker/compose.yaml) and run `docker compose pull` then `docker compose up -d`. Your data stays in place.

## Stop, restart, uninstall

| Action | Command |
| --- | --- |
| Stop | `docker compose stop` |
| Restart | `docker compose start` |
| See the log | `docker compose logs newmoney` |
| Remove the service and keep the data | `docker compose down` |
| Delete everything, **data included** | `docker compose down -v` |

NovaCompte restarts by itself with the machine. The last command erases the `newmoney-data` volume: make a full export first.

## If there is a problem

- **Port 8000 is already taken** (error at start): choose another one with `NEWMONEY_PORT` in `.env`, then use this port in the address.
- **"Address not allowed"**: the name typed in the browser is not in `NEWMONEY_ALLOWED_HOSTS`. Use the IP address, or declare the name.
- **"Direct access refused"**: `NEWMONEY_TRUSTED_PROXIES` is set and the request does not come from this address (see [HTTPS access through a reverse proxy](#https-access-through-a-reverse-proxy)).
- **The service keeps restarting**: the log gives the reason, in French, for example an unreadable value in `.env`.
- **The download or the build fails**: check the internet access, then run the same command again.
- **The site asks for the password after each restart**: this is intended, the database is locked as long as nobody has opened it.
- **Forgotten password**: on the lock screen, "Forgotten password?" asks for the recovery key and then a new password. Without this key, the data cannot be recovered.
