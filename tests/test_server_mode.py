"""Tests of the Docker server mode configuration (backend.server_mode) and its use at startup."""

import logging
import re

import pytest

import backend.database as db_module
from backend import app_settings, serve, server_mode
from backend.security import setup_token
from backend.security.state import security_state


def test_disabled_without_variable(monkeypatch):
    """Without NEWMONEY_MODE the server mode is off and its lists are empty."""
    monkeypatch.delenv("NEWMONEY_MODE", raising=False)
    assert server_mode.enabled() is False
    assert server_mode.allowed_hosts() == frozenset()
    assert server_mode.trusted_proxies() == ()


def test_allowed_hosts_are_lowercased_and_trimmed(monkeypatch):
    """Declared host names are lowercased, trimmed and blanks dropped."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_ALLOWED_HOSTS", " Money.Exemple.fr , ,other.lan")
    assert server_mode.allowed_hosts() == frozenset({"money.exemple.fr", "other.lan"})


def test_trusted_proxies_accept_ip_and_cidr(monkeypatch):
    """Trusted proxies accept single addresses and CIDR networks."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "192.168.1.10, 10.8.0.0/24")
    assert server_mode.is_trusted_proxy("192.168.1.10")
    assert server_mode.is_trusted_proxy("10.8.0.5")
    assert not server_mode.is_trusted_proxy("192.168.0.38")
    assert not server_mode.is_trusted_proxy("testclient")
    assert not server_mode.is_trusted_proxy(None)


def test_unreadable_trusted_proxy_names_the_variable(monkeypatch):
    """An unreadable proxy value raises an error naming the variable."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "not-an-address")
    with pytest.raises(ValueError, match="NEWMONEY_TRUSTED_PROXIES"):
        server_mode.trusted_proxies()


def test_server_mode_requires_data_dir(monkeypatch):
    """The server mode requires NEWMONEY_DATA_DIR."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.delenv("NEWMONEY_DATA_DIR", raising=False)
    assert "NEWMONEY_DATA_DIR" in server_mode.check_configuration()


def test_check_configuration_reports_unreadable_proxies(monkeypatch, tmp_path):
    """check_configuration reports an unreadable proxy list and accepts a valid one."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "garbage")
    assert "NEWMONEY_TRUSTED_PROXIES" in server_mode.check_configuration()
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "10.0.0.1")
    assert server_mode.check_configuration() is None


def test_check_configuration_is_silent_outside_server_mode(monkeypatch):
    """check_configuration has nothing to say outside the server mode."""
    monkeypatch.delenv("NEWMONEY_MODE", raising=False)
    monkeypatch.delenv("NEWMONEY_DATA_DIR", raising=False)
    assert server_mode.check_configuration() is None


def test_read_data_dir_uses_variable_in_server_mode(monkeypatch, tmp_path):
    """In server mode the data folder comes from NEWMONEY_DATA_DIR."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path))
    assert app_settings.read_data_dir() == tmp_path


def test_missing_volume_reports_data_dir_missing(monkeypatch, tmp_path):
    """Server mode with a data folder that does not exist: status is data_dir_missing, nothing is created."""
    absent = tmp_path / "absent"
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(absent))
    monkeypatch.setattr(db_module, "DATA_ROOT", absent)
    assert security_state.status() == "data_dir_missing"
    assert not absent.exists()


def test_serve_refuses_server_mode_without_data_dir(monkeypatch, capsys):
    """serve exits with code 2 and a message when NEWMONEY_DATA_DIR is missing."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.delenv("NEWMONEY_DATA_DIR", raising=False)
    assert serve.main([]) == 2
    assert "NEWMONEY_DATA_DIR" in capsys.readouterr().err


def test_check_configuration_rejects_loopback_proxy(monkeypatch, tmp_path):
    """A loopback address or network among the proxies is refused."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path))
    for value in ("127.0.0.1", "127.0.0.0/8", "::1", "10.0.0.1, 0.0.0.0/0"):
        monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", value)
        assert "bouclage" in server_mode.check_configuration(), value


def test_trusted_proxy_with_host_bits_is_refused(monkeypatch, tmp_path):
    """A proxy address followed by a prefix (192.168.1.10/24) is refused instead of trusting the /24."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "192.168.1.10/24")
    with pytest.raises(ValueError, match="NEWMONEY_TRUSTED_PROXIES"):
        server_mode.trusted_proxies()
    assert "NEWMONEY_TRUSTED_PROXIES" in server_mode.check_configuration()
    assert not server_mode.is_trusted_proxy("192.168.0.50")


def test_writable_data_folder_is_accepted(tmp_path):
    """is_writable is true for a folder the process can write to."""
    assert server_mode.is_writable(tmp_path) is True
    assert server_mode.is_writable(tmp_path / "absent") is False


def test_unwritable_data_folder_names_the_folder_and_chown(monkeypatch, tmp_path):
    """A data folder the process cannot write to is reported with its path and the chown command."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("NEWMONEY_TRUSTED_PROXIES", raising=False)
    monkeypatch.setattr(server_mode, "is_writable", lambda folder: False)
    problem = server_mode.check_configuration()
    assert str(tmp_path) in problem and "chown 1000:1000" in problem


def test_missing_data_folder_is_left_to_the_lock_screen(monkeypatch, tmp_path):
    """A data folder that does not exist is not a startup error (the lock screen reports it)."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path / "absent"))
    monkeypatch.delenv("NEWMONEY_TRUSTED_PROXIES", raising=False)
    assert server_mode.check_configuration() is None


class _FakeServer:
    """Stand-in for uvicorn.Server: records its Config and pretends it started and stopped."""

    instances: list = []

    def __init__(self, config):
        """Keep the config and register the instance."""
        self.config = config
        self.started = True
        self.should_exit = False
        _FakeServer.instances.append(self)

    def run(self):
        """Do nothing: the test only checks what serve prepared."""


@pytest.fixture
def fake_uvicorn(monkeypatch):
    """Replace uvicorn.Server in backend.serve and keep the root logger as it was."""
    _FakeServer.instances = []
    monkeypatch.setattr(serve.uvicorn, "Server", _FakeServer)
    monkeypatch.setattr(serve.runtime, "attach_server", lambda server: None)
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    yield _FakeServer
    root.handlers[:] = handlers
    root.setLevel(level)


def test_serve_exits_2_on_unwritable_data_folder(monkeypatch, tmp_path, capsys, fake_uvicorn):
    """serve exits with code 2 and the chown message instead of starting on a read-only folder."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(server_mode, "is_writable", lambda folder: False)
    assert serve.main([]) == 2
    assert "chown 1000:1000" in capsys.readouterr().err
    assert fake_uvicorn.instances == []


def test_serve_gives_uvicorn_a_short_graceful_shutdown(monkeypatch, tmp_path, fake_uvicorn):
    """In server mode uvicorn waits at most 10 s for open connections, so a restart is not blocked."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "192.168.1.10")
    assert serve.main([]) == 0
    config = fake_uvicorn.instances[0].config
    assert config.timeout_graceful_shutdown == 10
    assert config.proxy_headers is False


def test_warnings_for_empty_lists_and_unmounted_folder(monkeypatch, tmp_path, caplog):
    """Empty proxy and host lists and a data folder that is not a mount point are logged as warnings."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "")
    monkeypatch.setenv("NEWMONEY_ALLOWED_HOSTS", "")
    monkeypatch.setattr(server_mode.os.path, "ismount", lambda path: False)
    with caplog.at_level(logging.WARNING, logger="backend.server_mode"):
        server_mode.log_warnings()
    warnings = [r.getMessage() for r in caplog.records if r.levelno == logging.WARNING]
    assert any("NEWMONEY_TRUSTED_PROXIES" in w and "accès direct" in w for w in warnings)
    assert any("NEWMONEY_ALLOWED_HOSTS" in w for w in warnings)
    assert any(str(tmp_path) in w and "volume monté" in w for w in warnings)


def test_no_warning_for_a_complete_configuration(monkeypatch, tmp_path, caplog):
    """A proxy, a host name and a mounted data folder give no warning; nothing outside the server mode."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "192.168.1.10")
    monkeypatch.setenv("NEWMONEY_ALLOWED_HOSTS", "money.exemple.fr")
    monkeypatch.setattr(server_mode.os.path, "ismount", lambda path: True)
    with caplog.at_level(logging.WARNING, logger="backend.server_mode"):
        server_mode.log_warnings()
        monkeypatch.delenv("NEWMONEY_MODE")
        monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "")
        server_mode.log_warnings()
    assert caplog.records == []


def test_serve_logs_the_warnings_at_startup(monkeypatch, tmp_path, caplog, fake_uvicorn):
    """serve calls log_warnings once the configuration is accepted."""
    monkeypatch.setenv("NEWMONEY_MODE", "server")
    monkeypatch.setenv("NEWMONEY_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("NEWMONEY_TRUSTED_PROXIES", "")
    with caplog.at_level(logging.WARNING, logger="backend.server_mode"):
        assert serve.main([]) == 0
    assert any("NEWMONEY_TRUSTED_PROXIES" in r.getMessage() for r in caplog.records)


def test_server_logging_shows_time_level_and_the_setup_token(monkeypatch, capsys):
    """The server-mode log handler writes INFO lines and the setup token with time and level to stderr."""
    root = logging.getLogger()
    handlers, level = root.handlers[:], root.level
    root.handlers[:] = []  # pytest's capture handlers would make basicConfig a no-op
    try:
        serve.configure_server_logging()
        assert root.level == logging.INFO
        logging.getLogger("backend.test").info("ligne INFO")
        token = setup_token.issue()
    finally:
        root.handlers[:] = handlers
        root.setLevel(level)
        setup_token.clear()
    err = capsys.readouterr().err
    assert re.search(r"^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d+ INFO backend\.test: ligne INFO$", err, re.M)
    assert re.search(
        rf"^\d{{4}}-\d\d-\d\d [\d:,]+ WARNING backend\.security\.setup_token: Jeton d'installation NovaCompte : {re.escape(token)}$",
        err,
        re.M,
    )
