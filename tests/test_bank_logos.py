"""Bank logos of the Banques tab (I-229): download (bank_api.fetch_logo), storage and serving.

The address of a logo comes with the bank list of Enable Banking (`logo` of /aspsps). New
Money keeps it when the user starts a connection, downloads the image once the connection is
committed, and serves it itself from /bank-sync/logos/{id}: showing the tab never reaches the
internet. Every network request goes to an httpx.MockTransport (FakeBank, tests/test_bank_sync.py).
"""

import hashlib
import itertools
import sqlite3
import time
from datetime import datetime, timezone

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, inspect
from sqlalchemy.exc import OperationalError
from sqlmodel import Session, SQLModel, create_engine, select

from backend.database import create_db_engine, get_db_session, init_db
from backend.main import app
from backend.models import BankLogo
from backend.services import bank_api, bank_sync
from backend.services.errors import NotFoundError
from tests.security_helpers import TEST_KEY
from tests.test_bank_sync import (  # noqa: F401  (bank and db are fixtures)
    APP_ID, KEY_TEXT, REDIRECT, bank, connect, db, locked_database, record_commits,
)

LOGO_URL = "https://enablebanking.com/brands/FR/Boursorama%20Banque/"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x01" * 40
JPEG = b"\xff\xd8\xff\xe0" + b"\x02" * 40
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x03" * 40
SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'


def serve(monkeypatch, handler) -> list[httpx.Request]:
    """Answer every request with `handler`; return the list the requests are recorded in."""
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    monkeypatch.setattr(bank_api, "_TRANSPORT", httpx.MockTransport(record))
    return seen


# ---- bank_api.fetch_logo ----


@pytest.mark.parametrize("data,media_type", [(PNG, "image/png"), (JPEG, "image/jpeg"), (WEBP, "image/webp")])
def test_fetch_logo_accepts_png_jpeg_and_webp_by_their_first_bytes(monkeypatch, data, media_type):
    # The type comes from the bytes, never from the header the server sends.
    serve(monkeypatch, lambda request: httpx.Response(200, content=data, headers={"Content-Type": "text/html"}))
    assert bank_api.fetch_logo(LOGO_URL) == (data, media_type)


def test_fetch_logo_waits_five_seconds_at_most_and_sends_no_token(monkeypatch):
    seen = serve(monkeypatch, lambda request: httpx.Response(200, content=PNG))
    bank_api.fetch_logo(LOGO_URL)
    (request,) = seen
    assert request.extensions["timeout"]["read"] == bank_api.LOGO_TIMEOUT_SECONDS == 5
    assert "Authorization" not in request.headers


@pytest.mark.parametrize("url", [
    "http://enablebanking.com/brands/FR/Boursorama%20Banque/",           # not https
    "https://evil.example/brands/FR/Boursorama%20Banque/",               # foreign host
    "https://enablebanking.com.evil.example/brands/x.png",               # look-alike host
    "https://evilenablebanking.com/brands/x.png",                        # look-alike host
    "https://user@evil.example@enablebanking.com/x.png",                 # credentials in the address
    "https://enablebanking.com:8443/brands/x.png",                       # other port
    "", None, "pas une adresse",
])
def test_fetch_logo_refuses_other_addresses_without_any_request(monkeypatch, url):
    seen = serve(monkeypatch, lambda request: httpx.Response(200, content=PNG))
    assert bank_api.fetch_logo(url) is None
    assert seen == []


def test_fetch_logo_accepts_a_subdomain_of_enablebanking(monkeypatch):
    serve(monkeypatch, lambda request: httpx.Response(200, content=PNG))
    assert bank_api.fetch_logo("https://cdn.enablebanking.com/brands/FR/x.png") == (PNG, "image/png")


@pytest.mark.parametrize("answer", [
    httpx.Response(200, content=SVG, headers={"Content-Type": "image/svg+xml"}),
    httpx.Response(200, content=b"<html>not an image</html>"),
    httpx.Response(200, content=b""),
    httpx.Response(404, content=PNG),
    httpx.Response(500, content=b"oops"),
])
def test_fetch_logo_refuses_what_is_not_a_png_jpeg_or_webp_image(monkeypatch, answer):
    serve(monkeypatch, lambda request: answer)
    assert bank_api.fetch_logo(LOGO_URL) is None


def test_fetch_logo_does_not_follow_a_redirect(monkeypatch):
    seen = serve(monkeypatch, lambda request: httpx.Response(302, headers={"Location": "https://evil.example/x.png"}))
    assert bank_api.fetch_logo(LOGO_URL) is None
    assert len(seen) == 1


def test_fetch_logo_takes_256_kilobytes_at_most(monkeypatch):
    limit = bank_api.LOGO_MAX_BYTES
    assert limit == 256 * 1024
    exact = PNG + b"\x00" * (limit - len(PNG))
    serve(monkeypatch, lambda request: httpx.Response(200, content=exact))
    assert bank_api.fetch_logo(LOGO_URL) == (exact, "image/png")
    serve(monkeypatch, lambda request: httpx.Response(200, content=exact + b"\x00"))
    assert bank_api.fetch_logo(LOGO_URL) is None


def test_fetch_logo_stops_reading_a_body_without_length_that_grows_too_big(monkeypatch):
    chunks = itertools.chain([PNG], itertools.repeat(b"\x00" * 65536, 10))
    sent = []

    def endless(request):
        def body():
            for chunk in chunks:
                sent.append(len(chunk))
                yield chunk
        return httpx.Response(200, content=body())

    serve(monkeypatch, endless)
    assert bank_api.fetch_logo(LOGO_URL) is None
    assert sum(sent) <= bank_api.LOGO_MAX_BYTES + 65536


@pytest.mark.parametrize("error", [httpx.ReadTimeout("slow"), httpx.ConnectTimeout("slow"), httpx.ConnectError("down")])
def test_fetch_logo_gives_up_quietly_on_a_timeout_or_a_network_failure(monkeypatch, error):
    def fail(request):
        raise error

    serve(monkeypatch, fail)
    assert bank_api.fetch_logo(LOGO_URL) is None


def test_fetch_logo_gives_up_when_the_whole_download_passes_five_seconds(monkeypatch):
    # A server that trickles its answer: each read is quick, the total is not.
    clock = itertools.count(start=0, step=3)
    monkeypatch.setattr(bank_api, "_clock", lambda: next(clock))

    def trickle(request):
        return httpx.Response(200, content=iter([PNG, b"\x00" * 10, b"\x00" * 10, b"\x00" * 10]))

    serve(monkeypatch, trickle)
    assert bank_api.fetch_logo(LOGO_URL) is None


# ---- bank_sync: kept at the start, downloaded after the commit, served from the base ----


def give_logo(bank, url: str | None = LOGO_URL) -> None:
    """Have the fake Enable Banking list a logo address for Boursorama (None: no logo)."""
    bank.aspsps[0]["logo"] = url


def versioned_url(logo: BankLogo) -> str:
    """Address status() gives for a stored logo: its id, then a short digest of its bytes."""
    return f"/bank-sync/logos/{logo.id}?v={hashlib.sha256(logo.data).hexdigest()[:12]}"


def logos(db: Session) -> list[BankLogo]:
    """Every stored logo row."""
    db.expire_all()
    return db.exec(select(BankLogo)).all()


def test_starting_a_connection_keeps_the_logo_address_and_downloads_nothing(db, bank):
    give_logo(bank)
    bank_sync.save_config(db, APP_ID, KEY_TEXT)
    bank_sync.start_connection(db, "Boursorama Banque", "FR", None)
    (logo,) = logos(db)
    assert (logo.bank_name, logo.country, logo.source_url, logo.data) == ("Boursorama Banque", "FR", LOGO_URL, None)
    assert bank.logo_requests == []


def test_completing_the_connection_downloads_the_logo_after_the_commit(db, bank):
    give_logo(bank)
    bank_sync.save_config(db, APP_ID, KEY_TEXT)
    bank_sync.start_connection(db, "Boursorama Banque", "FR", None)
    record_commits(db, bank)
    bank.on_logo_request = lambda: bank.events.append(f"logo, pending changes: {bool(db.new or db.dirty or db.deleted)}")
    status = bank_sync.complete_connection(db, f"{REDIRECT}?state={bank.last_state}&code=c1")
    # The connection is committed, then the logo is read, then stored by a commit of its own.
    assert bank.events[-3:] == ["commit", "logo, pending changes: False", "commit"]
    (logo,) = logos(db)
    assert logo.data == bank.logo_bytes and logo.media_type == "image/png" and logo.fetched_at is not None
    assert status["sessions"][0]["logo_url"] == versioned_url(logo)
    assert bank.logo_requests == [LOGO_URL]


def test_no_write_lock_is_held_while_the_logo_is_downloaded(tmp_path, bank):
    """Another writer (an import, the MCP server) must not wait on the logo: SQLite's write lock is free."""
    path = tmp_path / "lock.db"
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)
    give_logo(bank)
    writes = []

    def try_a_write():
        other = sqlite3.connect(path, timeout=0, isolation_level=None)
        try:
            # A real write, committed: a shared lock left open would make the COMMIT fail too.
            other.execute("BEGIN IMMEDIATE")
            other.execute("INSERT INTO persons (name, sort_order) VALUES ('Autre écrivain', 0)")
            other.execute("COMMIT")
            writes.append("free")
        except sqlite3.OperationalError as error:
            writes.append(str(error))
        finally:
            other.close()

    bank.on_logo_request = try_a_write
    with Session(engine) as session:
        connect(session, bank)
    assert writes == ["free"]
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT name FROM persons").scalars().all() == ["Autre écrivain"]
    engine.dispose()


def test_status_has_no_logo_url_without_downloaded_data(db, bank):
    connect(db, bank)                                       # no logo in the bank list
    assert bank_sync.status(db)["sessions"][0]["logo_url"] is None
    assert logos(db) == []


@pytest.mark.parametrize("failure", ["svg", "foreign", "http", "down", "404"])
def test_a_failed_download_is_silent_and_leaves_the_name(db, bank, failure):
    url = {"foreign": "https://evil.example/logo.png", "http": "http://enablebanking.com/brands/x/"}.get(failure, LOGO_URL)
    give_logo(bank, url)
    if failure == "svg":
        bank.logo_bytes = SVG
    elif failure == "down":
        bank.logo_down = True
    elif failure == "404":
        bank.logo_status = 404
    status = connect(db, bank)                              # no exception for the user
    (connection,) = status["sessions"]
    assert connection["state"] == "authorized" and connection["logo_url"] is None
    (logo,) = logos(db)
    assert logo.data is None and logo.media_type is None
    if failure in ("foreign", "http"):
        assert bank.logo_requests == []


def test_a_failed_download_is_tried_again_at_the_next_connection(db, bank):
    give_logo(bank)
    bank.logo_down = True
    connect(db, bank)
    bank.logo_down = False
    status = connect(db, bank)
    assert status["sessions"][0]["logo_url"] is not None
    assert len(bank.logo_requests) == 2


def test_a_reconnected_bank_keeps_its_logo_without_downloading_it_again(db, bank):
    give_logo(bank)
    connect(db, bank)
    first = logos(db)[0].data
    connect(db, bank)                                       # renewal
    bank_sync.delete_connection(db, bank_sync.status(db)["sessions"][0]["id"])
    assert logos(db)[0].data == first                       # disconnecting keeps it too
    status = connect(db, bank)                              # reconnection
    assert status["sessions"][0]["logo_url"] == versioned_url(logos(db)[0])
    assert bank.logo_requests == [LOGO_URL]


def test_status_never_reaches_the_network(db, bank):
    give_logo(bank)
    connect(db, bank)
    bank.calls.clear(); bank.logo_requests.clear()
    bank_sync.status(db)
    assert bank.calls == [] and bank.logo_requests == []


def test_forgetting_everything_deletes_the_logos(db, bank):
    give_logo(bank)
    connect(db, bank)
    assert logos(db)
    bank_sync.delete_config(db)
    assert logos(db) == []


def test_a_database_failure_while_storing_the_logo_is_silent(db, bank, monkeypatch):
    give_logo(bank)
    bank_sync.save_config(db, APP_ID, KEY_TEXT)
    bank_sync.start_connection(db, "Boursorama Banque", "FR", None)
    original_commit = Session.commit

    def failing_after_download(session):
        if bank.logo_requests:
            locked_database(session)
        original_commit(session)

    monkeypatch.setattr(Session, "commit", failing_after_download)
    status = bank_sync.complete_connection(db, f"{REDIRECT}?state={bank.last_state}&code=c1")
    monkeypatch.setattr(Session, "commit", original_commit)
    assert status["sessions"][0]["state"] == "authorized" and status["sessions"][0]["logo_url"] is None


def test_logo_gives_the_bytes_and_their_type_or_not_found(db, bank):
    give_logo(bank)
    connect(db, bank)
    (logo,) = logos(db)
    assert bank_sync.logo(db, logo.id) == (bank.logo_bytes, "image/png")
    with pytest.raises(NotFoundError):
        bank_sync.logo(db, 99999)
    db.add(BankLogo(bank_name="Sans image", country="FR", source_url=LOGO_URL))
    db.commit()
    empty = db.exec(select(BankLogo).where(BankLogo.bank_name == "Sans image")).one()
    with pytest.raises(NotFoundError):
        bank_sync.logo(db, empty.id)


def test_one_logo_row_per_bank_and_country(db):
    db.add(BankLogo(bank_name="Banque", country="FR"))
    db.commit()
    db.add(BankLogo(bank_name="Banque", country="FR"))
    with pytest.raises(Exception):
        db.commit()
    db.rollback()
    db.add(BankLogo(bank_name="Banque", country="BE", data=PNG, media_type="image/png",
                    fetched_at=datetime.now(timezone.utc)))
    db.commit()


def test_init_db_creates_the_logo_table_on_an_existing_base(tmp_path):
    engine = create_db_engine(tmp_path / "old.db", TEST_KEY)
    init_db(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("DROP TABLE bank_logos")
    assert "bank_logos" not in inspect(engine).get_table_names()
    init_db(engine)
    assert "bank_logos" in inspect(engine).get_table_names()
    columns = {column["name"] for column in inspect(engine).get_columns("bank_logos")}
    assert columns == {"id", "bank_name", "country", "source_url", "data", "media_type", "fetched_at"}
    engine.dispose()


def test_logo_address_changes_when_an_id_is_reused_for_another_image(db, bank):
    """SQLite gives an emptied table's ids again: after "Tout effacer", another bank's logo may get
    id 1 again. The browser keeps a logo a day, so the address must change with the image."""
    give_logo(bank)
    first = connect(db, bank)["sessions"][0]["logo_url"]
    first_id = logos(db)[0].id
    bank_sync.delete_config(db)
    bank.logo_bytes = b"\x89PNG\r\n\x1a\n" + b"un-autre-logo" * 5
    second = connect(db, bank)["sessions"][0]["logo_url"]
    assert logos(db)[0].id == first_id
    assert second != first and second.startswith(f"/bank-sync/logos/{first_id}?v=")


def fail_on_logo_statement(db: Session, which: int) -> list[str]:
    """Make the `which`-th SQL statement on bank_logos fail as a locked database (once); return the failures."""
    seen, failed = [], []

    def before(conn, cursor, statement, parameters, context, executemany):
        if "bank_logos" not in statement:
            return
        seen.append(statement)
        if len(seen) == which:
            failed.append(statement)
            raise OperationalError(statement, parameters, sqlite3.OperationalError("database is locked"))

    event.listen(db.get_bind(), "before_cursor_execute", before)
    return failed


@pytest.mark.parametrize("which", [1, 2])
def test_a_database_failure_around_the_download_never_fails_the_connection(db, bank, which):
    """The connection is committed before the logo: a failure of the logo's first read (1) or of
    its reload after the download (2) is ignored, the bank is connected and shows its name."""
    give_logo(bank)
    bank_sync.save_config(db, APP_ID, KEY_TEXT)
    bank_sync.start_connection(db, "Boursorama Banque", "FR", None)
    failed = fail_on_logo_statement(db, which)
    status = bank_sync.complete_connection(db, f"{REDIRECT}?state={bank.last_state}&code=c1")
    assert failed
    (connection,) = status["sessions"]
    assert connection["state"] == "authorized" and connection["logo_url"] is None
    assert len(bank.logo_requests) == which - 1


def test_fetch_logo_gives_up_after_five_seconds_in_all_whatever_step_is_slow(monkeypatch):
    """One deadline for the whole download, name resolution and connection included: a server
    that never answers holds the user LOGO_TIMEOUT_SECONDS at most (here shortened)."""
    monkeypatch.setattr(bank_api, "LOGO_TIMEOUT_SECONDS", 0.3)

    def stalled(request):
        time.sleep(1.5)
        return httpx.Response(200, content=PNG)

    serve(monkeypatch, stalled)
    started = time.monotonic()
    assert bank_api.fetch_logo(LOGO_URL) is None
    assert time.monotonic() - started < 1.0


# ---- route GET /bank-sync/logos/{id} ----


@pytest.fixture
def client(tmp_path):
    """Test client on a file database (as tests/test_bank_sync_api.py)."""
    engine = create_engine(f"sqlite:///{tmp_path / 'test.db'}", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(engine)

    def override_get_db_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_logo_route_serves_the_bytes_with_safe_headers(client, bank):
    give_logo(bank)
    client.put("/bank-sync/config", json={"application_id": APP_ID, "private_key_pem": KEY_TEXT})
    client.post("/bank-sync/sessions", json={"bank": "Boursorama Banque", "country": "FR"})
    status = client.post("/bank-sync/sessions/complete",
                         json={"returned_url": f"{REDIRECT}?state={bank.last_state}&code=c1"}).json()
    url = status["sessions"][0]["logo_url"]
    answer = client.get(url)
    assert answer.status_code == 200 and answer.content == bank.logo_bytes
    assert answer.headers["content-type"] == "image/png"
    assert answer.headers["x-content-type-options"] == "nosniff"
    assert answer.headers["cache-control"] == "private, max-age=86400"
    assert client.get("/bank-sync/logos/99999").status_code == 404


@pytest.mark.real_security
def test_logo_route_is_behind_the_route_guard():
    assert TestClient(app).get("/bank-sync/logos/1").status_code in (401, 423)
