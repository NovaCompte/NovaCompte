"""Bank connection through Enable Banking: configuration, connections, account links and bank logos.

Holds the four tables bank_sync_config, bank_sessions, bank_account_links and bank_logos.
Enable Banking is only reached through bank_api, and only on a user action: status() reads the
database alone. The private key never leaves this module: no return value, error message or
log carries it.

Connecting a bank takes two steps, because the bank sends the user back to an address New
Money may not serve (the user copies it from the browser): start_connection() stores a
pending row with the `state` of the request, complete_connection() matches the pasted
address with it by that `state` and turns it into an authorized connection with its accounts.

A bank's logo (its tile in the Banques tab) is downloaded once, at the end of its first
connection, from the address the bank list gave when the connection started; it is then
served from the database (logo()), so showing the tab never reaches the internet.

fetch_preview() reads a linked account at the bank and hands the answer, written as an
in-memory OFX file, to the regular import preview: duplicates, categories, commit and undo
are those of any imported file.
"""

import hashlib
import logging
import re
import secrets
import unicodedata
from datetime import date, datetime, timedelta, timezone

from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session, func, select

from backend.models import Account, BankAccountLink, BankLogo, BankSession, BankSyncConfig, ImportBatch, Transaction
from backend.services import bank_api
from backend.services.bank_api import BankApi, normalize_key, parse_return_url
from backend.services.bank_statement import (
    build_statement,
    replace_reused_references,
    skipped_notice,
    statement_to_ofx,
)
from backend.services.errors import NotFoundError, ServiceError, ValidationError
from backend.services.import_dispatch import analyze_import

logger = logging.getLogger(__name__)

CONFIG_ID = 1
# A pending request older than this is forgotten: the bank's authorization page has long expired.
PENDING_LIFETIME = timedelta(hours=1)
# Consent asked for when the bank does not say how long it allows.
DEFAULT_CONSENT_SECONDS = 90 * 86400
# Asked below the bank's maximum, by this much (at most 1 % of it): asking for exactly the
# maximum was refused by Enable Banking on 10/12/2026 for Boursorama (180 days), most likely
# because its clock runs a little behind ours, which puts the end date beyond the maximum.
CONSENT_MARGIN_SECONDS = 86400
# Files built from a bank's answer are named banque-<bank>-<date>.ofx (see the design).
BANK_FILE_PREFIX = "banque-"
# Address under which status() tells the page to load a stored logo (routers/bank_sync.py).
LOGO_ROUTE = "/bank-sync/logos/"
# A new fetch starts this many days before the last imported operation: the bank may book an
# operation a few days after its date, and the overlap comes back as exact duplicates.
FETCH_OVERLAP_DAYS = 10


class ConfigNotSaved(ServiceError):
    """The database refused a write of the configuration row (HTTP 503: retrying may work)."""

    status_code = 503

    def __init__(self, text: str) -> None:
        super().__init__(text, text)


def _refuse(text: str) -> ValidationError:
    """A ValidationError whose user-facing text is also the REST detail (French in both)."""
    return ValidationError(text, text)


def _commit_config(session: Session, text: str) -> None:
    """Commit a change that writes or deletes the configuration row, without ever leaking the key.

    A database error at this commit ("database is locked", a concurrent first save, a full
    disk) would otherwise reach the client as a 500 and uvicorn's log as a traceback, and
    SQLAlchemy's message keeps the start and the end of each bound parameter: the PEM header
    and tail of the key. The session is rolled back and a French ConfigNotSaved (`text`) is
    raised `from None`, so the original exception is neither chained nor shown.
    """
    try:
        session.commit()
    except SQLAlchemyError:
        session.rollback()
        raise ConfigNotSaved(text) from None


def _now() -> datetime:
    """Current time, UTC-aware."""
    return datetime.now(timezone.utc)


def _as_utc(value: datetime | None) -> datetime | None:
    """Read a stored datetime as UTC.

    SQLite keeps no time zone: a UTC datetime written aware comes back naive. Every datetime
    of these tables is written in UTC, so a naive value is UTC.
    """
    if value is None or value.tzinfo is not None:
        return value
    return value.replace(tzinfo=timezone.utc)


def _parse_utc(text: str | None) -> datetime | None:
    """Parse an ISO datetime from the API into a UTC-aware datetime (None when absent or unreadable)."""
    if not text:
        return None
    try:
        return _as_utc(datetime.fromisoformat(text)).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def mask_iban(iban: str | None) -> str | None:
    """Shorten an IBAN to its first and last four characters ("FR76...0143"), enough to recognise it."""
    if not iban:
        return None
    compact = iban.replace(" ", "")
    return compact if len(compact) <= 8 else f"{compact[:4]}...{compact[-4:]}"


def _config(session: Session) -> BankSyncConfig | None:
    """The stored application, or None when the bank connection is not configured."""
    return session.get(BankSyncConfig, CONFIG_ID)


def api_for(session: Session) -> BankApi:
    """A client for the stored application; ValidationError when none is configured."""
    api = _stored_api(session)
    if api is None:
        raise _refuse("Connexion bancaire non configurée : déclarez d'abord l'application Enable Banking dans l'onglet Banques.")
    return api


def _stored_api(session: Session) -> BankApi | None:
    """A client for the stored application, or None when none is configured.

    Taken before the configuration is changed or deleted, so that the sessions can still be
    closed with the key that opened them once the change is committed.
    """
    config = _config(session)
    return BankApi(config.application_id, config.private_key_pem.encode("utf-8")) if config else None


def _close_quietly(api: BankApi | None, session_ids: list[str]) -> None:
    """End sessions at Enable Banking as well as possible, ignoring every failure.

    Called only AFTER the local deletion is committed: a call can take up to the client's
    timeout, and holding SQLite's write lock that long would make other writers (an import,
    the MCP server) fail with "database is locked"; and if the commit failed, the consent
    must not already be withdrawn at the bank. Forgetting must succeed even when Enable
    Banking is down, refuses the key, or the stored key is unreadable, which is why every
    exception is swallowed (none is logged, so nothing can leak the key). A consent left
    open expires on its own at the bank.
    """
    if api is None:
        return
    for session_id in session_ids:
        try:
            api.close_session(session_id)
        except Exception:  # best effort by design, see the docstring
            pass


def _forget_connection(session: Session, connection: BankSession) -> str | None:
    """Delete a connection and its links (no commit, no call to the bank); return its session id."""
    for link in session.exec(select(BankAccountLink).where(BankAccountLink.bank_session_id == connection.id)).all():
        session.delete(link)
    session.delete(connection)
    return connection.session_id


def _forget_all_connections(session: Session) -> list[str]:
    """Delete every connection, pending ones included, and every link (no commit, no call to
    the bank); return the session ids to close at Enable Banking once committed."""
    connections = session.exec(select(BankSession)).all()
    for link in session.exec(select(BankAccountLink)).all():
        session.delete(link)
    for connection in connections:
        session.delete(connection)
    return [c.session_id for c in connections if c.session_id]


def _purge_stale_pending(session: Session) -> None:
    """Delete the pending requests older than PENDING_LIFETIME (no commit)."""
    limit = _now() - PENDING_LIFETIME
    for pending in session.exec(select(BankSession).where(BankSession.status == "pending")).all():
        if _as_utc(pending.created_at) < limit:
            session.delete(pending)


def _open_account(session: Session, account_id: int | None) -> Account | None:
    """The NovaCompte account a link points to, when it still exists and is open."""
    if account_id is None:
        return None
    account = session.get(Account, account_id)
    return account if account is not None and not account.is_closed else None


def _last_bank_import(session: Session, account_id: int) -> datetime | None:
    """When the account last received an import built from a bank's answer (UTC), if ever."""
    statement = (
        select(ImportBatch.imported_at)
        .where(ImportBatch.account_id == account_id, ImportBatch.filename.startswith(BANK_FILE_PREFIX))
        .order_by(ImportBatch.imported_at.desc())
        .limit(1)
    )
    return _as_utc(session.exec(statement).first())


def _link_row(session: Session, link: BankAccountLink) -> dict:
    """One account of a connection as status() shows it.

    `account_id` and `account_name` are None when the linked NovaCompte account vanished or is
    closed: the link then counts as not imported, without any change to the stored row.
    """
    account = _open_account(session, link.account_id)
    return {
        "link_id": link.id,
        "name": link.name,
        "account_type": link.account_type,
        "iban_masked": link.iban_masked,
        "account_id": account.id if account else None,
        "account_name": account.name if account else None,
        "last_import_at": _last_bank_import(session, account.id) if account else None,
    }


def _logo_url(session: Session, bank_name: str, country: str) -> str | None:
    """Local address of the bank's stored logo, None while none was downloaded.

    LOGO_ROUTE + id, then `?v=` and the first 12 hex digits of the image's SHA-256: the route
    ignores the parameter, but the browser keeps a logo a day (routers/bank_sync.py) and an id
    comes back for another image (SQLite reuses the ids of an emptied table after "Tout
    effacer", and another data folder has its own id 1): an address that follows the bytes
    never shows a stale logo. Hashing a few logos of 256 KB at most costs nothing next to a page.
    """
    row = session.exec(
        select(BankLogo.id, BankLogo.data).where(
            BankLogo.bank_name == bank_name, BankLogo.country == country, BankLogo.data.is_not(None)
        )
    ).first()
    if row is None:
        return None
    logo_id, data = row
    return f"{LOGO_ROUTE}{logo_id}?v={hashlib.sha256(data).hexdigest()[:12]}"


def status(session: Session) -> dict:
    """Configuration and authorized connections with their accounts, read from the database only.

    Never calls Enable Banking (the screens show it on every visit), nor the logo host, and
    never returns the key. A connection is "authorized" while its consent lasts, "expired"
    afterwards; a consent withdrawn at the bank is only discovered when the bank is read.
    Pending requests are left out. `logo_url` is the local address of the bank's logo, None
    when none was downloaded (the tile then shows the name).
    """
    config = _config(session)
    now = _now()
    connections = session.exec(
        select(BankSession).where(BankSession.status == "authorized").order_by(BankSession.id)
    ).all()
    shown = []
    for connection in connections:
        valid_until = _as_utc(connection.valid_until)
        links = session.exec(
            select(BankAccountLink).where(BankAccountLink.bank_session_id == connection.id).order_by(BankAccountLink.id)
        ).all()
        shown.append({
            "id": connection.id,
            "bank_name": connection.bank_name,
            "country": connection.country,
            "state": "authorized" if valid_until is not None and valid_until > now else "expired",
            "valid_until": valid_until,
            "logo_url": _logo_url(session, connection.bank_name, connection.country),
            "accounts": [_link_row(session, link) for link in links],
        })
    return {
        "configured": config is not None,
        "application_id": config.application_id if config else None,
        "sessions": shown,
    }


def save_config(session: Session, application_id: str, private_key_pem: str) -> dict:
    """Check the application id and key with Enable Banking, then store them.

    Nothing is stored when the key is unreadable (ValidationError) or Enable Banking refuses
    or cannot be reached (bank_api errors). Once the new application is verified, a different
    application id closes every connection at Enable Banking with the previous key (failures
    ignored) and deletes the connections and their links; the same id (a new key for the
    same application) keeps them. A database failure at the commit stores nothing and raises
    ConfigNotSaved, never the database error (see _commit_config). Returns what the user
    needs to check the application: name, environment, active flag and registered return
    addresses.
    """
    application_id = (application_id or "").strip()
    if not application_id:
        raise _refuse("Identifiant de l'application manquant : copiez-le depuis le panneau de contrôle d'Enable Banking.")
    key_pem = normalize_key(private_key_pem or "")
    application = BankApi(application_id, key_pem).application()
    config = _config(session)
    previous_api, to_close = None, []
    if config is not None and config.application_id != application_id:
        # The connections belong to the previous application: the new one cannot read them.
        # Forgotten here, closed after the commit with the previous key, taken before it changes.
        previous_api = _stored_api(session)
        to_close = _forget_all_connections(session)
    config = config or BankSyncConfig(id=CONFIG_ID, application_id=application_id, private_key_pem="")
    config.application_id = application_id
    config.private_key_pem = key_pem.decode("utf-8")
    config.created_at = _now()
    session.add(config)
    _commit_config(session, "Impossible d'enregistrer la configuration dans la base. Réessayez.")
    _close_quietly(previous_api, to_close)
    return {
        "name": application.get("name"),
        "environment": application.get("environment"),
        "active": bool(application.get("active")),
        "redirect_urls": list(application.get("redirect_urls") or []),
    }


def delete_config(session: Session) -> None:
    """Forget everything: empty the four tables (logos included), then close each session at Enable Banking (failures ignored)."""
    api = _stored_api(session)
    to_close = _forget_all_connections(session)
    for logo in session.exec(select(BankLogo)).all():
        session.delete(logo)
    config = _config(session)
    if config is not None:
        session.delete(config)
    _commit_config(session, "Impossible d'effacer la configuration dans la base. Réessayez.")
    _close_quietly(api, to_close)


def _country_code(country: str) -> str:
    """Normalise a country to its upper-case ISO code; ValidationError when it is not two letters."""
    code = (country or "").strip().upper()
    if len(code) != 2 or not code.isalpha():
        raise _refuse("Pays invalide : attendu un code de deux lettres, par exemple FR.")
    return code


def list_banks(session: Session, country: str) -> dict:
    """Banks of `country` offering account information, sorted by name, and the application's return addresses.

    `max_days` is the longest consent the bank grants, in days (None when it does not say).
    """
    api = api_for(session)
    banks = api.banks(_country_code(country))
    redirect_urls = list(api.application().get("redirect_urls") or [])
    shown = [
        {
            "name": bank["name"],
            "country": bank.get("country"),
            "max_days": bank["maximum_consent_validity"] // 86400 if bank.get("maximum_consent_validity") else None,
            "beta": bool(bank.get("beta")),
        }
        for bank in banks
    ]
    return {"banks": sorted(shown, key=lambda b: b["name"].casefold()), "redirect_urls": redirect_urls}


def _choose_redirect_url(registered: list[str], wanted: str | None) -> str:
    """The return address to send: `wanted` when given (it must be registered), else the first registered one."""
    if not registered:
        raise _refuse(
            "L'application Enable Banking n'a aucune adresse de retour : ajoutez-en une dans le panneau "
            "de contrôle d'Enable Banking, puis recommencez."
        )
    if wanted is None:
        return registered[0]
    wanted = wanted.strip()
    if wanted not in registered:
        raise _refuse(
            "Cette adresse de retour n'est pas déclarée dans l'application Enable Banking. "
            "Adresses déclarées : " + ", ".join(registered) + "."
        )
    return wanted


def start_connection(session: Session, bank: str, country: str, redirect_url: str | None) -> dict:
    """Ask the bank for a read consent; return the page the user must open and the return address used.

    The consent lasts a day less than the bank allows (`maximum_consent_validity`, see
    CONSENT_MARGIN_SECONDS), 90 days when it does not say. A pending row with the request's `state` is stored only once Enable Banking
    has accepted the request, with the address of the bank's logo from the bank list (nothing
    is downloaded here: see complete_connection).
    """
    api = api_for(session)
    _purge_stale_pending(session)
    session.commit()
    chosen_url = _choose_redirect_url(list(api.application().get("redirect_urls") or []), redirect_url)
    code = _country_code(country)
    wanted = (bank or "").strip().casefold()
    aspsp = next((b for b in api.banks(code) if b["name"].casefold() == wanted), None)
    if aspsp is None:
        raise _refuse(f"Banque « {(bank or '').strip()} » introuvable pour le pays {code}.")
    maximum = aspsp.get("maximum_consent_validity")
    seconds = maximum - min(CONSENT_MARGIN_SECONDS, maximum // 100) if maximum else DEFAULT_CONSENT_SECONDS
    state = secrets.token_urlsafe(24)
    url = api.start_authorization(aspsp["name"], aspsp.get("country") or code, chosen_url, state, seconds)
    _remember_logo_address(session, aspsp["name"], aspsp.get("country") or code, aspsp.get("logo"))
    session.add(BankSession(
        bank_name=aspsp["name"],
        country=aspsp.get("country") or code,
        status="pending",
        state=state,
        redirect_url=chosen_url,
        # The validity asked for, replaced by the one the bank grants once authorized.
        valid_until=_now() + timedelta(seconds=seconds),
    ))
    session.commit()
    return {"url": url, "redirect_url": chosen_url}


def _remember_logo_address(session: Session, bank_name: str, country: str, url: object) -> None:
    """Keep the address of a bank's logo given by the bank list (no commit, no download).

    A bank without a logo address leaves its row as it is. An image already downloaded stays,
    even if the address changed: a reconnected bank keeps its logo.
    """
    if not isinstance(url, str) or not url:
        return
    logo = session.exec(select(BankLogo).where(BankLogo.bank_name == bank_name, BankLogo.country == country)).first()
    logo = logo or BankLogo(bank_name=bank_name, country=country)
    logo.source_url = url
    session.add(logo)


def _download_logo_quietly(session: Session, bank_name: str, country: str) -> None:
    """Download the bank's logo when its address is known and no image is stored yet; ignore every failure.

    Called after the connection is committed, never inside its transaction: the download may
    take up to bank_api.LOGO_TIMEOUT_SECONDS and SQLite's write lock must stay free meanwhile
    (only a read precedes the call, and reads take no lock that outlives them). The image is
    then stored by a commit of its own. A database failure anywhere here (the first read, the
    reload after the download, the commit) is rolled back and ignored, like a failed download:
    the connection is already committed and must not end in an error, the tile shows the name
    and the next connection tries again.
    """
    try:
        row = session.exec(
            select(BankLogo.id, BankLogo.source_url).where(
                BankLogo.bank_name == bank_name, BankLogo.country == country, BankLogo.data.is_(None)
            )
        ).first()
        if row is None or not row[1]:
            return
        logo_id, url = row
        downloaded = bank_api.fetch_logo(url)
        if downloaded is None:
            return
        logo = session.get(BankLogo, logo_id)
        if logo is None or logo.data is not None:
            return
        logo.data, logo.media_type = downloaded
        logo.fetched_at = _now()
        session.add(logo)
        session.commit()
    except SQLAlchemyError:
        session.rollback()


def logo(session: Session, logo_id: int) -> tuple[bytes, str]:
    """Stored image of a bank's logo and its media type; NotFoundError when there is none."""
    stored = session.get(BankLogo, logo_id)
    if stored is None or stored.data is None or not stored.media_type:
        raise NotFoundError("Logo introuvable.", "Logo introuvable.")
    return stored.data, stored.media_type


def _account_name(account: dict) -> str:
    """Display name of a bank account: its name, else its product, else its details."""
    return account.get("name") or account.get("product") or account.get("details") or "(sans nom)"


def complete_connection(session: Session, returned_url: str) -> dict:
    """Finish a connection from the address the bank sent the user back to; return the full status().

    The pending request is found by the `state` of that address. Each account of a former
    connection to the same bank (same name and country) that the new one gives again (same
    `identification_hash`) moves to the new one, with its link. A former connection left with
    no account (or that never had one) is deleted and closed at Enable Banking once that is
    committed (failure ignored); otherwise it keeps its other accounts, links and consent:
    a second login sharing a joint account (I-223), accounts not ticked at this renewal, or a
    bank that gave no account this time (C-271). Nothing is stored when
    the address is unusable or Enable Banking refuses the code; the pending request is kept,
    so the same address can be pasted again after a failure to reach Enable Banking. Once
    committed, the bank's logo is downloaded when it is not stored yet (_download_logo_quietly).
    """
    _purge_stale_pending(session)
    session.commit()
    try:
        code, state = parse_return_url(returned_url or "")
        pending = session.exec(
            select(BankSession).where(BankSession.status == "pending", BankSession.state == state)
        ).first()
        if pending is None:
            raise _refuse("Cette adresse ne correspond à aucune connexion en cours. Relancez la connexion à la banque.")
        api = api_for(session)
        created = api.create_session(code)
    except ServiceError as error:
        # C-232: the reason, never the code nor the state, so a refusal can be read in the log.
        logger.info("Fin de connexion bancaire refusée : %s", error.message)
        raise
    session_id = created.get("session_id")
    try:
        _store_connection(session, pending, created)
    except BaseException as error:
        # The code is used up: a session nothing here remembers would stay open at the bank.
        session.rollback()
        _close_quietly(api, [session_id] if session_id else [])
        if isinstance(error, SQLAlchemyError):
            text = "Impossible d'enregistrer la connexion dans la base. Relancez la connexion à la banque."
            raise ConfigNotSaved(text) from None
        raise
    return status(session)


def _store_connection(session: Session, pending: BankSession, created: dict) -> None:
    """Commit the connection Enable Banking just created in place of its pending request.

    Then close the connections it replaces (see complete_connection) and fetch the logo.
    """
    api = api_for(session)
    accounts = created.get("accounts") or []
    # Counts and field names only, never an account detail. An empty list is the usual sign of
    # an application in restricted mode whose accounts at this bank were never linked (C-231).
    logger.info("Connexion bancaire « %s » : %d compte(s) donné(s) par Enable Banking (champs : %s)",
                pending.bank_name, len(accounts), ", ".join(sorted(created)))

    same_bank = session.exec(
        select(BankSession).where(
            BankSession.status == "authorized",
            BankSession.bank_name == pending.bank_name,
            BankSession.country == pending.country,
        )
    ).all()
    new_hashes = {account.get("identification_hash") for account in accounts} - {None, ""}
    replaced: list[BankSession] = []
    carried: dict[str, int] = {}
    for old in same_bank:
        old_links = session.exec(
            select(BankAccountLink).where(BankAccountLink.bank_session_id == old.id).order_by(BankAccountLink.id)
        ).all()
        found_again = [link for link in old_links if link.identification_hash in new_hashes]
        for link in found_again:
            if _open_account(session, link.account_id) is not None:
                carried[link.identification_hash] = link.account_id
            session.delete(link)
        if len(found_again) == len(old_links):  # nothing left in it, or it never had an account
            replaced.append(old)

    pending.status = "authorized"
    pending.state = None
    pending.session_id = created.get("session_id")
    pending.valid_until = _parse_utc((created.get("access") or {}).get("valid_until")) or _as_utc(pending.valid_until)
    session.add(pending)
    session.flush()
    given: set[int] = set()
    for account in accounts:
        identification_hash = account.get("identification_hash") or ""
        # An empty hash never matches, and a NovaCompte account goes to one link only, even if
        # the bank returned two accounts with the same hash.
        target = carried.get(identification_hash) if identification_hash else None
        if target in given:
            target = None
        if target is not None:
            given.add(target)
        session.add(BankAccountLink(
            bank_session_id=pending.id,
            identification_hash=identification_hash,
            uid=account.get("uid"),
            name=_account_name(account),
            account_type=account.get("cash_account_type") or "",
            iban_masked=mask_iban((account.get("account_id") or {}).get("iban")),
            account_id=target,
        ))
    to_close = [session_id for session_id in (_forget_connection(session, old) for old in replaced) if session_id]
    bank_name, country = pending.bank_name, pending.country
    session.commit()
    _close_quietly(api, to_close)
    _download_logo_quietly(session, bank_name, country)


def delete_connection(session: Session, connection_id: int) -> None:
    """Disconnect a bank: delete it and its links, then close its session at Enable Banking (failure ignored).

    The local deletion always succeeds: an Enable Banking that is unreachable or refuses the
    closing does not block it, as in delete_config. The user asked NovaCompte to forget the
    bank, and a consent left open expires on its own.
    """
    connection = session.get(BankSession, connection_id)
    if connection is None or connection.status != "authorized":
        raise NotFoundError("Connexion bancaire introuvable.", "Connexion bancaire introuvable.")
    api = _stored_api(session)
    session_id = _forget_connection(session, connection)
    session.commit()
    _close_quietly(api, [session_id] if session_id else [])


def set_link(session: Session, link_id: int, account_id: int | None) -> dict:
    """Make a bank account feed a NovaCompte account, or no account (None); return its status() row.

    Refused (ValidationError) when the NovaCompte account does not exist, is closed, or is
    already fed by another bank account: two feeds would import the same operations twice.
    """
    link = session.get(BankAccountLink, link_id)
    if link is None:
        raise NotFoundError("Compte de la banque introuvable.", "Compte de la banque introuvable.")
    if account_id is not None:
        account = session.get(Account, account_id)
        if account is None:
            raise _refuse("Compte NovaCompte introuvable.")
        if account.is_closed:
            raise _refuse(f"Le compte « {account.name} » est clos : choisissez un compte ouvert.")
        other = session.exec(
            select(BankAccountLink).where(BankAccountLink.account_id == account_id, BankAccountLink.id != link_id)
        ).first()
        if other is not None:
            raise _refuse(
                f"Le compte « {account.name} » est déjà alimenté par « {other.name} ». "
                "Deux comptes de la banque ne peuvent pas alimenter le même compte NovaCompte."
            )
    link.account_id = account_id
    session.add(link)
    session.commit()
    session.refresh(link)
    return _link_row(session, link)


def default_date_from(session: Session, account_id: int, today: date) -> date | None:
    """Start of the period to ask the bank for: the last imported operation, minus FETCH_OVERLAP_DAYS.

    Only imported operations (with an import_batch_id, from any file, not only the bank's)
    dated today at the latest count: an operation typed by hand, or a future one (a scheduled
    payment entered ahead), says nothing about what the bank already gave. None when the
    account has no such operation: the caller then asks for the longest period the bank allows.
    """
    statement = select(func.max(Transaction.date)).where(
        Transaction.account_id == account_id,
        Transaction.import_batch_id.is_not(None),
        Transaction.date <= today,
    )
    last = session.exec(statement).one()
    return last - timedelta(days=FETCH_OVERLAP_DAYS) if last else None


def _bank_file_name(bank_name: str, today: date) -> str:
    """Name of the file built from a bank's answer: banque-<bank>-<YYYY-MM-DD>.ofx.

    The bank part is the name without accents, in lower case, each run of other characters
    turned into one dash. The prefix is what _last_bank_import looks for in the import batches.
    """
    plain = unicodedata.normalize("NFKD", bank_name).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
    return f"{BANK_FILE_PREFIX}{slug + '-' if slug else ''}{today.isoformat()}.ofx"


def _stored_references(session: Session, account_id: int) -> dict[str, list[tuple[date, float, str]]]:
    """External id to (date, amount, bank label) of the account's operations that have one."""
    stored: dict[str, list[tuple[date, float, str]]] = {}
    statement = select(
        Transaction.external_id, Transaction.date, Transaction.amount, Transaction.raw_payee
    ).where(Transaction.account_id == account_id, Transaction.external_id.is_not(None))
    for external_id, day, amount, payee in session.exec(statement).all():
        stored.setdefault(external_id, []).append((day, amount, payee or ""))
    return stored


def fetch_preview(session: Session, link_id: int, date_from: date | None = None, today: date | None = None) -> dict:
    """Read a linked bank account and return the regular import preview of its operations.

    The answer is the result of import_dispatch.analyze_import (token for commit_import,
    summary, lines, ledger balance), plus `account_id` (the NovaCompte account it is for) and
    `date_notice` (the lines left out: pending, other currency, undated, unreadable amount;
    None when none was). The period starts at `date_from` when given, else at
    default_date_from(), else it is the longest the bank allows. `today` is for the tests.

    Refused before any call to the bank: unknown link (NotFoundError), link fed into no New
    Money account, NovaCompte account vanished or closed, expired connection, bank account
    without uid, `date_from` after today (ValidationError). The bank is read before
    analyze_import runs, so a bank failure (bank_api errors, the reading's deadline included)
    leaves no cached file. Nothing is written to the database before or during the calls to
    the bank: no write lock is held while waiting for it.
    """
    link = session.get(BankAccountLink, link_id)
    if link is None:
        raise NotFoundError("Compte de la banque introuvable.", "Compte de la banque introuvable.")
    if link.account_id is None:
        raise _refuse(
            f"« {link.name} » n'alimente aucun compte NovaCompte : choisissez un compte dans l'onglet Banques."
        )
    account = _open_account(session, link.account_id)
    if account is None:
        raise _refuse(
            f"Le compte NovaCompte alimenté par « {link.name} » n'existe plus ou est clos : "
            "choisissez un autre compte dans l'onglet Banques."
        )
    connection = session.get(BankSession, link.bank_session_id)
    valid_until = _as_utc(connection.valid_until) if connection is not None else None
    if connection is None or connection.status != "authorized" or valid_until is None or valid_until <= _now():
        raise _refuse("Connexion expirée : reconnectez la banque dans l'onglet Banques.")
    if not link.uid:
        raise _refuse(
            f"La banque n'a pas donné d'identifiant pour « {link.name} » : reconnectez la banque dans l'onglet Banques."
        )
    today = today or date.today()
    if date_from is not None and date_from > today:
        raise _refuse("La date de début ne peut pas être dans le futur.")
    api = api_for(session)

    account_id, currency, uid = account.id, account.currency, link.uid
    filename = _bank_file_name(connection.bank_name, today)
    start = date_from if date_from is not None else default_date_from(session, account_id, today)

    # One deadline for both calls (bank_api.FETCH_DEADLINE_SECONDS): see BankApi.read_account.
    balances, transactions = api.read_account(uid, start)

    statement = build_statement(transactions, balances, currency, today)
    replace_reused_references(statement.lines, _stored_references(session, account_id))
    preview = analyze_import(session, account_id, filename, statement_to_ofx(statement))
    preview["account_id"] = account_id
    preview["date_notice"] = skipped_notice(statement.skipped)
    return preview
