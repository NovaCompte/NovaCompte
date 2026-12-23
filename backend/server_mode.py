"""Configuration of the Docker server mode, read from environment variables.

The Windows executable never sets NEWMONEY_MODE, so none of this applies to it. Every function
reads the environment at each call (no caching): tests, and an operator fixing a container, can
change the variables without reloading the module.

Variables:
- NEWMONEY_MODE: "server" turns the server mode on.
- NEWMONEY_DATA_DIR: the fixed data folder (the mounted volume); settings.json is ignored.
- NEWMONEY_ALLOWED_HOSTS: comma-separated host names accepted by the application.
- NEWMONEY_TRUSTED_PROXIES: comma-separated addresses or CIDR networks of the reverse proxies
  whose forwarding headers may be believed.
"""

import ipaddress
import logging
import os
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

MODE_ENV = "NEWMONEY_MODE"
DATA_DIR_ENV = "NEWMONEY_DATA_DIR"
ALLOWED_HOSTS_ENV = "NEWMONEY_ALLOWED_HOSTS"
TRUSTED_PROXIES_ENV = "NEWMONEY_TRUSTED_PROXIES"

_Network = ipaddress.IPv4Network | ipaddress.IPv6Network


def enabled() -> bool:
    """Tell whether the server mode is on (NEWMONEY_MODE is "server")."""
    return os.environ.get(MODE_ENV) == "server"


def data_dir() -> Path | None:
    """Return the folder named by NEWMONEY_DATA_DIR, or None when the variable is absent or blank."""
    value = os.environ.get(DATA_DIR_ENV, "").strip()
    return Path(value) if value else None


def allowed_hosts() -> frozenset[str]:
    """Return the accepted host names (lowercase, trimmed, blanks dropped); empty outside the server mode."""
    if not enabled():
        return frozenset()
    parts = os.environ.get(ALLOWED_HOSTS_ENV, "").split(",")
    return frozenset(part.strip().lower() for part in parts if part.strip())


def trusted_proxies() -> tuple[_Network, ...]:
    """Return the trusted proxy networks; empty outside the server mode.

    Each item is read with strict=True: "192.168.1.10/24" (host bits set) is refused instead of
    silently trusting the whole /24, a likely typo for the proxy's own address.
    Raises ValueError, naming the variable, when an item is not an address or a network.
    """
    if not enabled():
        return ()
    networks = []
    for part in os.environ.get(TRUSTED_PROXIES_ENV, "").split(","):
        value = part.strip()
        if not value:
            continue
        try:
            networks.append(ipaddress.ip_network(value, strict=True))
        except ValueError as error:
            raise ValueError(f"{TRUSTED_PROXIES_ENV}: valeur illisible {value!r}") from error
    return tuple(networks)


def is_trusted_proxy(host: str | None) -> bool:
    """Tell whether host is a literal IP address inside a trusted proxy network (a name or None is not)."""
    if not host:
        return False
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    try:
        networks = trusted_proxies()
    except ValueError:
        return False  # a misconfigured list trusts nobody; check_configuration reports it at startup
    return any(address.version == network.version and address in network for network in networks)


def is_writable(folder: Path) -> bool:
    """Tell whether a file can be created in folder, by creating (and deleting) a temporary one.

    A real attempt rather than os.access: it is what the application will do, and os.access
    does not see every case (ACLs, read-only mounts).
    """
    try:
        with tempfile.TemporaryFile(dir=folder):
            return True
    except OSError:
        return False


def check_configuration() -> str | None:
    """Return a French error message when the server mode is badly configured, else None.

    Checked at startup: the data folder must be named and, when it exists, writable by the
    process (a bind-mounted folder created by Docker belongs to root, while the image runs as
    uid 1000); the proxy list must be readable and free of loopback networks. A data folder
    that does not exist is not an error here: the lock screen reports it (data_dir_missing).
    """
    if not enabled():
        return None
    folder = data_dir()
    if folder is None:
        return f"Mode serveur : la variable {DATA_DIR_ENV} (dossier de données) est obligatoire."
    if folder.is_dir() and not is_writable(folder):
        return (
            f"Mode serveur : impossible d'écrire dans le dossier de données {folder}. "
            "Il doit appartenir à l'utilisateur 1000 du conteneur : sur l'hôte, lancez "
            "chown 1000:1000 sur le dossier monté (par exemple : chown 1000:1000 data)."
        )
    try:
        networks = trusted_proxies()
    except ValueError as error:
        return f"Mode serveur : {error}"
    loopbacks = (ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1/128"))
    if any(n.version == lo.version and n.overlaps(lo) for n in networks for lo in loopbacks):
        # A loopback peer would keep 127.0.0.1 as its client and pass for the server itself.
        return f"Mode serveur : {TRUSTED_PROXIES_ENV} ne doit pas contenir d'adresse de bouclage (127.0.0.0/8, ::1)."
    return None


def log_warnings() -> None:
    """Log a WARNING for each risky but accepted server-mode setting; nothing outside the server mode.

    Called once at startup by backend.serve, after check_configuration accepted the settings:
    - no trusted proxy: the forwarding headers are ignored and any peer reaches the server
      directly over plain HTTP;
    - no declared host name: only localhost, IP literals and the container name pass the Host
      check, so the public name of the reverse proxy gets 400;
    - a data folder that is not a mount point: the data would go to the container's own layer
      or an anonymous volume and be lost with it.
    """
    if not enabled():
        return
    if not os.environ.get(TRUSTED_PROXIES_ENV, "").strip():
        logger.warning(
            "Mode serveur : %s est vide, l'accès direct en HTTP est autorisé (aucun proxy de confiance)",
            TRUSTED_PROXIES_ENV,
        )
    if not allowed_hosts():
        logger.warning(
            "Mode serveur : %s est vide, seuls localhost, les adresses IP et le nom du conteneur sont acceptés "
            "comme adresse du serveur",
            ALLOWED_HOSTS_ENV,
        )
    folder = data_dir()
    if folder is not None and folder.is_dir() and not os.path.ismount(folder):
        logger.warning(
            "Mode serveur : le dossier de données %s n'est pas un volume monté, les données seraient perdues "
            "avec le conteneur",
            folder,
        )
