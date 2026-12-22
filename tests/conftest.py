"""Shared fixtures. Everything is synthetic: example.org addresses, invented names and handles, temp databases."""
import threading

import pytest

from oneknock.registry import Registry


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t

    def forward(self, hours):
        self.t += hours * 3600


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def reg(tmp_path, clock):
    return Registry(tmp_path / "registry.db", clock=clock)


@pytest.fixture
def served(tmp_path):
    """A real server on a free loopback port, in open (no-token) mode. Yields (base_url, registry)."""
    from oneknock.server import make_server

    registry = Registry(tmp_path / "served.db")
    httpd = make_server(registry, "127.0.0.1", 0)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}", registry
    finally:
        httpd.shutdown()
        httpd.server_close()
