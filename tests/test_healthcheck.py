"""python -m app.healthcheck: the web port for web and all, the SMTP listener
for worker (docker-compose.yml, the Dockerfile's HEALTHCHECK)."""

import socket
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from app.healthcheck import main, smtp_accepts, web_answers


def free_port() -> int:
    """A port nothing listens on (bound, then released)."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.fixture
def listener() -> Iterator[int]:
    """A TCP listener on 127.0.0.1, as the worker's SMTP listener."""
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen()
        yield int(server.getsockname()[1])


def serve(status: int) -> tuple[HTTPServer, int]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(status if self.path == "/healthz" else 404)
            self.end_headers()

        def log_message(self, *args: object) -> None:
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, int(server.server_address[1])


@pytest.fixture
def web() -> Iterator[int]:
    server, port = serve(200)
    yield port
    server.shutdown()
    server.server_close()


def test_the_worker_is_healthy_when_the_smtp_port_accepts(listener: int) -> None:
    assert smtp_accepts(listener)
    assert main(["worker"], {"SMTP_PORT": str(listener)}) == 0
    # ROLE decides without an argument, as for python -m app.
    assert main([], {"ROLE": "worker", "SMTP_PORT": str(listener)}) == 0


def test_the_worker_is_unhealthy_while_the_smtp_port_is_closed() -> None:
    port = free_port()
    assert not smtp_accepts(port, timeout=1)
    assert main(["worker"], {"SMTP_PORT": str(port)}) == 1


def test_web_and_all_check_the_web_port_only(web: int) -> None:
    closed = str(free_port())
    for role in ("web", "all"):
        # The SMTP port plays no part: a second ROLE=all replica waits for the
        # worker lock without a listener and still serves the web app.
        assert main([role], {"PORT": str(web), "SMTP_PORT": closed}) == 0
    assert main([], {"PORT": str(web)}) == 0
    assert main(["web"], {"PORT": closed}) == 1


def test_a_web_answer_other_than_200_is_unhealthy() -> None:
    server, port = serve(503)
    try:
        assert not web_answers(port)
    finally:
        server.shutdown()
        server.server_close()


def test_the_default_ports_are_8080_and_2525(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[tuple[str, int]] = []
    monkeypatch.setattr(
        "app.healthcheck.smtp_accepts", lambda port: seen.append(("smtp", port)) or True
    )
    monkeypatch.setattr(
        "app.healthcheck.web_answers", lambda port: seen.append(("web", port)) or True
    )
    assert main(["worker"], {}) == 0
    assert main(["all"], {"SMTP_PORT": ""}) == 0
    assert seen == [("smtp", 2525), ("web", 8080)]


def test_an_unknown_role_or_port_is_an_error() -> None:
    assert main(["mail"], {}) == 2
    assert main(["worker"], {"SMTP_PORT": "smtp"}) == 2
