"""Single instance and port selection of the Windows launcher (launcher/instance.py)."""

import json
import os
import socket
import subprocess
import sys
import threading
import time
import uuid
from contextlib import closing, contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from launcher import instance

ROOT = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="named mutex is Windows only")


def _unique_mutex_name() -> str:
    """A mutex name no real NovaCompte (nor another test) uses."""
    return "Local\\NewMoneyTest" + uuid.uuid4().hex


def _free_tcp_port() -> int:
    with closing(socket.socket()) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def _stub_server(payload: dict):
    """Serve `payload` as JSON on /health on a free local port; yield the port."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


# A simulated launcher: take the mutex, then either serve /health on the port (first launch)
# or wait for the first launch's server and print its port (second launch).
SIMULATED_LAUNCHER = """
import json, sys, threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
from launcher import instance

name, port, started_log = sys.argv[1], int(sys.argv[2]), sys.argv[3]
if instance.acquire(name):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"status": "ok", "app": "new-money"}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def log_message(self, *args):
            pass
    time.sleep(0.3)  # the mutex is taken, the server is not up yet: the second launch must wait
    server = HTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    with open(started_log, "a") as log:
        log.write("server started\\n")
    print("started", flush=True)
    sys.stdin.read()
    server.shutdown()
    server.server_close()
else:
    for _ in range(100):
        found = instance.find_running(range(port, port + 1))
        if found is not None:
            print("opened", found, flush=True)
            break
        time.sleep(0.1)
    else:
        print("nothing", flush=True)
"""


def test_second_acquire_in_another_process_is_refused():
    name = _unique_mutex_name()
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import sys; from launcher import instance; "
            "print(instance.acquire(sys.argv[1]), flush=True); sys.stdin.read()",
            name,
        ],
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout.readline().strip() == "True"
        assert instance.acquire(name) is False
    finally:
        holder.stdin.close()
        holder.wait(timeout=10)


def test_acquire_is_free_again_once_the_holder_exits():
    name = _unique_mutex_name()
    holder = subprocess.run(
        [sys.executable, "-c", "import sys; from launcher import instance; print(instance.acquire(sys.argv[1]))", name],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert holder.stdout.strip() == "True"
    assert instance.acquire(name) is True


def test_find_running_returns_the_port_of_a_new_money_server():
    with _stub_server({"status": "ok", "app": "new-money"}) as port:
        assert instance.find_running(range(port, port + 1)) == port


def test_find_running_ignores_a_server_answering_without_app():
    with _stub_server({"status": "ok"}) as port:
        assert instance.find_running(range(port, port + 1)) is None


def test_find_running_ignores_another_application():
    with _stub_server({"status": "ok", "app": "other"}) as port:
        assert instance.find_running(range(port, port + 1)) is None


@contextmanager
def _garbage_server(reply: bytes):
    """A raw socket server that answers any connection with `reply`, which is not valid HTTP."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()

    def serve():
        while True:
            try:
                connection, _ = listener.accept()
            except OSError:
                return
            with connection:
                connection.recv(4096)
                connection.sendall(reply)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        yield listener.getsockname()[1]
    finally:
        listener.close()
        thread.join(timeout=5)


REPLIES = [b"garbage that is not http\r\n\r\n", b"HTTP/1.1 200 OK\r\nContent-Length: 50\r\n\r\nshort", b""]
@pytest.mark.parametrize("reply", REPLIES)
def test_find_running_ignores_a_program_that_does_not_speak_http(reply):
    with _garbage_server(reply) as port:
        assert instance.find_running(range(port, port + 1)) is None


def test_find_running_ignores_the_system_proxy():
    """A proxy configured on the machine must not sit between the launcher and 127.0.0.1.

    Runs in a fresh interpreter: urllib reads the proxy settings once, when its opener is built.
    """
    dead_proxy = f"http://127.0.0.1:{_free_tcp_port()}"
    env = {**os.environ, "HTTP_PROXY": dead_proxy, "http_proxy": dead_proxy}
    with _stub_server({"status": "ok", "app": "new-money"}) as port:
        result = subprocess.run(
            [sys.executable, "-c", "import sys; from launcher import instance; "
             "print(instance.find_running(range(int(sys.argv[1]), int(sys.argv[1]) + 1)))", str(port)],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
        )
    assert result.stdout.strip() == str(port), result.stderr


def test_acquire_twice_in_the_same_process_stays_true():
    name = _unique_mutex_name()
    assert instance.acquire(name) is True
    assert instance.acquire(name) is True


def test_acquire_without_windows_raises_a_clear_error(monkeypatch):
    monkeypatch.setattr(instance, "_kernel32", None)
    with pytest.raises(RuntimeError):
        instance.acquire(_unique_mutex_name())


def test_find_running_returns_none_when_nothing_listens():
    port = _free_tcp_port()
    assert instance.find_running(range(port, port + 1)) is None


def test_find_running_skips_ports_without_a_new_money_server():
    with _stub_server({"status": "ok", "app": "new-money"}) as port:
        silent = _free_tcp_port()
        assert instance.find_running([silent, port]) == port


def test_free_port_returns_the_first_port_when_free():
    port = _free_tcp_port()
    assert instance.free_port(range(port, port + 1)) == port


def test_free_port_skips_an_occupied_port():
    with closing(socket.socket()) as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        taken = busy.getsockname()[1]
        free = _free_tcp_port()
        assert instance.free_port([taken, free]) == free


def test_free_port_skips_a_port_another_program_listens_on_for_every_address():
    """A server on 0.0.0.0 (all addresses) still lets 127.0.0.1 be bound on Windows: the port is not free.

    Taking it would steal the 127.0.0.1 connections of that other program.
    """
    with closing(socket.socket()) as busy:
        busy.bind(("0.0.0.0", 0))
        busy.listen()
        taken = busy.getsockname()[1]
        free = _free_tcp_port()
        assert instance.free_port([taken, free]) == free


def test_free_port_gives_back_the_port_of_a_server_that_has_just_stopped():
    """Outside Windows, the connections a server closed keep its port reserved for some thirty seconds.

    A restart must find the same port again, else Claude keeps calling the former one.
    """
    with closing(socket.create_server(("127.0.0.1", 0))) as server:  # with the same options as uvicorn
        port = server.getsockname()[1]
        with closing(socket.create_connection(("127.0.0.1", port))) as client:
            accepted, _ = server.accept()
            accepted.close()  # the server hangs up first, as uvicorn does when it stops
            assert client.recv(1) == b""
    assert instance.free_port([port]) == port


def test_free_port_raises_when_every_port_is_taken():
    with closing(socket.socket()) as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        taken = busy.getsockname()[1]
        with pytest.raises(OSError):
            instance.free_port([taken])


def test_two_quick_launches_start_a_single_server(tmp_path):
    """Review Focus 4: two double-clicks in a row give one server, the second opens on the first."""
    name = _unique_mutex_name()
    port = _free_tcp_port()
    started_log = tmp_path / "started.log"
    command = [sys.executable, "-c", SIMULATED_LAUNCHER, name, str(port), str(started_log)]
    launches = [
        subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        for _ in range(2)
    ]
    try:
        outputs = []
        for launch in launches:
            outputs.append(launch.stdout.readline().strip())
        assert sorted(outputs) == sorted(["started", f"opened {port}"])
        assert started_log.read_text().count("server started") == 1
    finally:
        for launch in launches:
            launch.stdin.close()
        for launch in launches:
            try:
                launch.wait(timeout=10)
            except subprocess.TimeoutExpired:
                launch.kill()
                launch.wait(timeout=10)


def test_release_frees_the_mutex_for_another_process():
    name = _unique_mutex_name()
    assert instance.acquire(name) is True
    instance.release(name)
    other = subprocess.run(
        [sys.executable, "-c", "import sys; from launcher import instance; print(instance.acquire(sys.argv[1]))", name],
        cwd=ROOT, capture_output=True, text=True, timeout=30,
    )
    assert other.stdout.strip() == "True"
    instance.release(name)  # not held any more: no-op


def test_check_command_says_new_money_already_runs():
    """`python -m launcher.instance` (start.bat) exits 1 with the French message while the mutex is held."""
    held = subprocess.Popen(
        [sys.executable, "-c", "import sys; from launcher import instance; "
         "print(instance.acquire(), flush=True); sys.stdin.read()"],
        cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    )
    try:
        first = held.stdout.readline().strip()
        if first != "True":
            pytest.skip("a real NovaCompte runs on this computer: the real mutex is taken")
        check = subprocess.run(
            [sys.executable, "-m", "launcher.instance"], cwd=ROOT, capture_output=True, timeout=30,
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
    finally:
        held.stdin.close()
        held.wait(timeout=10)
    assert check.returncode == 1
    assert "NovaCompte tourne déjà" in check.stderr.decode("utf-8")
    free = subprocess.run([sys.executable, "-m", "launcher.instance"], cwd=ROOT, capture_output=True, timeout=30)
    assert free.returncode == 0
