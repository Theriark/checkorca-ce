"""Container health check: python -m app.healthcheck [web|worker|all].

Without an argument the ROLE setting decides, as for python -m app. Exit 0
means healthy:
- web and all: GET /healthz on 127.0.0.1:PORT answers 200.
- worker: the SMTP listener accepts a TCP connection on 127.0.0.1:SMTP_PORT,
  so the worker is healthy once mail can come in, not as soon as the process
  runs. The connection is closed at once, before the greeting; the listener
  counts no message for it.

all checks the web port only. Its worker opens the SMTP listener only while it
holds the worker lock (app/worker/loop.py), so a second ROLE=all replica waits
for the lock and still serves the web app, and Dokploy publishes no SMTP port
(docs/ci-cd.md). Compose runs one worker, which takes the lock at start.

Only the standard library and the environment: no settings validation, no
database, so the check stays cheap and answers within TIMEOUT_SECONDS.
"""

import os
import socket
import sys
import urllib.request
from collections.abc import Mapping, Sequence
from typing import Final

TIMEOUT_SECONDS: Final = 3.0
ROLES: Final = ("web", "worker", "all")


def _port(environ: Mapping[str, str], name: str, default: int) -> int:
    value = environ.get(name, "").strip()
    return int(value) if value else default


def web_answers(port: int, timeout: float = TIMEOUT_SECONDS) -> bool:
    """GET /healthz on 127.0.0.1:port answers 200."""
    url = f"http://127.0.0.1:{port}/healthz"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as answer:
            return bool(answer.status == 200)
    except OSError:
        return False


def smtp_accepts(port: int, timeout: float = TIMEOUT_SECONDS) -> bool:
    """A TCP connection to 127.0.0.1:port is accepted."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def healthy(role: str, environ: Mapping[str, str]) -> bool:
    if role == "worker":
        return smtp_accepts(_port(environ, "SMTP_PORT", 2525))
    return web_answers(_port(environ, "PORT", 8080))


def main(
    argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None
) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    environ = os.environ if environ is None else environ
    role = (args[0] if args else environ.get("ROLE", "") or "all").strip().lower()
    if role not in ROLES:
        print(f"healthcheck: unknown role {role!r}", file=sys.stderr)
        return 2
    try:
        return 0 if healthy(role, environ) else 1
    except ValueError:
        print("healthcheck: PORT or SMTP_PORT is not a number", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
