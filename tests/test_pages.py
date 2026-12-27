"""The list comes one page at a time, with how many there are in all. Synthetic people only."""
import threading

import pytest

from oneknock.client import Client, ClientError
from oneknock.mcp_server import call_tool
from oneknock.registry import Registry
from oneknock.server import Direct, make_server


@pytest.fixture
def reg(tmp_path):
    reg = Registry(tmp_path / "r.db", pepper="p")
    for i in range(7):
        pid = reg.claim("alice" if i % 2 else "bob", {"email": f"p{i}@example.org"}, "email", f"Person {i}")["person"]["person_id"]
        if i < 5:
            reg.sent("alice" if i % 2 else "bob", pid)
        if i < 2:
            reg.reply("alice", "replied", pid)
    return reg


def test_pages_cover_everyone_once_in_one_order(reg):
    whole = [p["person_id"] for p in reg.people()]
    pages = [reg.page(limit=3, offset=o) for o in (0, 3, 6, 9)]
    assert [p["total"] for p in pages] == [7] * 4
    assert [len(p["people"]) for p in pages] == [3, 3, 1, 0]
    assert [v["person_id"] for p in pages for v in p["people"]] == whole
    assert len(reg.page(limit=3, offset=-5)["people"]) == 3


def test_the_total_counts_only_what_the_filters_let_through(reg):
    assert reg.page(state="sent", limit=2)["total"] == 5
    assert reg.page(state="claimed", limit=1)["total"] == 2
    assert reg.page(reply="none", limit=1)["total"] == 3
    assert reg.page(reply="replied", owner="alice", limit=1)["total"] == 1
    assert reg.page(q="person", state="sent", limit=2, offset=4) == {"people": reg.people(q="person", state="sent")[4:], "total": 5}
    assert reg.page(q="nobody at all") == {"people": [], "total": 0}


def test_an_expired_claim_and_a_stop_are_counted_as_what_they_are(reg):
    reg.suppress("alice", reg.people(reply="replied")[0]["person_id"])
    real = reg.clock
    reg.clock = lambda: real() + 365 * 86400
    assert [reg.page(state=s)["total"] for s in ("claimed", "expired", "sent", "do_not_contact")] == [0, 2, 4, 1]
    for s in ("expired", "sent", "do_not_contact"):
        assert {p["state"] for p in reg.people(state=s)} == {s}


def test_an_agent_is_told_how_many_there_are_and_can_go_on(reg):
    out = call_tool(Direct(reg, "alice"), "oneknock_list", {"limit": 5})
    assert (len(out["people"]), out["total"]) == (5, 7)
    assert len(call_tool(Direct(reg, "alice"), "oneknock_list", {"limit": 5, "offset": 5})["people"]) == 2


def test_the_same_page_over_http(reg):
    httpd = make_server(reg, "127.0.0.1", 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    try:
        who = Client(base, operator="alice")
        assert who.page(limit=5, offset=5) == reg.page(limit=5, offset=5)
        assert who.page(state="sent", limit=2)["total"] == 5
        assert len(who.people()) == 7
        with pytest.raises(ClientError, match="number"):
            who.page(offset="soon")
    finally:
        httpd.shutdown()
        httpd.server_close()
