"""Run the NovaCompte server from start.bat and start.ps1.

Same as `uvicorn backend.main:app --host <host> --port <port>`, except that the uvicorn
Server is registered in backend.runtime, so a route can stop it cleanly once its answer is
sent (see backend.runtime.request_stop), and that it holds the single-instance mutex of the
launcher while it runs: never two servers on the same database. A NovaCompte older than 2.1
takes no mutex, so the port must also be free on 127.0.0.1 and on all addresses (see
launcher.instance.free_port): Windows lets 127.0.0.1 be bound while an older server listens on
0.0.0.0, and both would then run. Usage:
python -m backend.serve [--host H] [--port P]
"""

import argparse
import logging
import sys

import uvicorn

from backend import runtime, server_mode

STARTUP_FAILURE = 3
"""Exit code of uvicorn's own command line when the server could not start."""
ALREADY_RUNNING = 4
"""Exit code when another NovaCompte (launcher or start.bat) holds the single-instance mutex."""
PORT_IN_USE = 5
"""Exit code when another program (most likely a NovaCompte older than 2.1) uses the port."""
CONFIG_ERROR = 2
"""Exit code when the server mode is badly configured (see backend.server_mode.check_configuration)."""
SERVER_LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"
"""Format of the application log lines in server mode (docker logs): time, level, logger, message."""
GRACEFUL_SHUTDOWN_SECONDS = 10
"""Server mode: how long uvicorn waits for open connections at exit. A long MCP stream must not
block the self-restart that follows a restore (Docker starts the process again once it exits)."""
PORT_IN_USE_MESSAGE = (
    "Le port {port} est déjà utilisé, probablement par un ancien NovaCompte : arrêtez-le (stop.bat) puis relancez."
)


def configure_server_logging() -> None:
    """Send the application's INFO and WARNING lines to stderr, with time and level (server mode).

    Without it only uvicorn's own loggers are configured and the application's lines fall back
    to Python's last-resort handler (warnings only, no time). The setup token is logged as a
    WARNING, so it reaches docker logs through this handler. basicConfig does nothing when the
    root logger already has a handler, which keeps an operator's own configuration.
    """
    logging.basicConfig(level=logging.INFO, format=SERVER_LOG_FORMAT, stream=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    """Parse --host and --port, take the mutex, check the port is free, run the server until it stops; return the exit code."""
    parser = argparse.ArgumentParser(description="Lance le serveur NovaCompte.")
    parser.add_argument("--host", default="127.0.0.1", help="adresse d'écoute (127.0.0.1 par défaut)")
    parser.add_argument("--port", type=int, default=8000, help="port d'écoute (8000 par défaut)")
    args = parser.parse_args(argv)
    if server_mode.enabled():
        # Docker server mode: one container owns the volume, so no named mutex and no port takeover.
        # proxy_headers=False keeps the connection's own address as the client address: the
        # trust in a reverse proxy is decided by the middleware, not by uvicorn.
        configure_server_logging()
        problem = server_mode.check_configuration()
        if problem:
            print(problem, file=sys.stderr)
            return CONFIG_ERROR
        server_mode.log_warnings()
        server = uvicorn.Server(
            uvicorn.Config(
                "backend.main:app",
                host=args.host,
                port=args.port,
                proxy_headers=False,
                timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_SECONDS,
            )
        )
        runtime.attach_server(server)
        server.run()
        return 0 if server.started else STARTUP_FAILURE
    from launcher import instance  # Windows only (mutex, port control): not imported in server mode

    if not instance.acquire(instance.MUTEX_NAME):
        print(instance.ALREADY_RUNNING_MESSAGE, file=sys.stderr)
        return ALREADY_RUNNING
    try:
        instance.free_port([args.port])
    except OSError:
        instance.release(instance.MUTEX_NAME)
        print(PORT_IN_USE_MESSAGE.format(port=args.port), file=sys.stderr)
        return PORT_IN_USE
    server = uvicorn.Server(uvicorn.Config("backend.main:app", host=args.host, port=args.port))
    runtime.attach_server(server)
    server.run()
    return 0 if server.started else STARTUP_FAILURE


if __name__ == "__main__":
    sys.exit(main())
