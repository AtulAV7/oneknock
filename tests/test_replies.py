"""Who answered: no reply, replied, or signed up."""
import sqlite3

import pytest

from oneknock.registry import Invalid, Registry


@pytest.fixture
def reg(tmp_path):
    return Registry(tmp_path / "r.db", pepper="p")


def _sent(reg, email, owner="alice"):
    pid = reg.claim(owner, {"email": email}, "email")["person"]["person_id"]
    reg.sent(owner, pid)
    return pid


def test_a_teammate_can_record_an_answer_and_filter_by_it(reg):
    a, b = _sent(reg, "a@example.org"), _sent(reg, "b@example.org")
    assert reg.people()[0]["reply"] is None
    assert reg.reply("bob", "replied", a)["outcome"] == "recorded"
    assert [p["person_id"] for p in reg.people(reply="replied")] == [a]
    assert [p["person_id"] for p in reg.people(reply="none")] == [b]
    reg.reply("bob", "signed_up", raw={"email": "a@example.org"})
    assert reg.people(reply="signed_up")[0]["reply"] == "signed_up"
    assert reg.stats()["replies"] == {"none": 1, "replied": 0, "signed_up": 1}
    reg.reply("bob", "none", a)
    assert reg.people(reply="signed_up") == []


def test_only_people_already_contacted_can_have_an_answer(reg):
    pid = reg.claim("alice", {"email": "a@example.org"}, "email")["person"]["person_id"]
    assert reg.reply("alice", "replied", pid)["outcome"] == "not_contacted"
    assert reg.reply("alice", "replied", 99)["outcome"] == "not_found"
    with pytest.raises(Invalid):
        reg.reply("alice", "maybe", pid)


def test_stop_erases_the_answer_and_a_merge_keeps_the_furthest(reg):
    a = _sent(reg, "a@example.org")
    reg.reply("alice", "replied", a)
    x = reg.claim("alice", {"x": "@asha_example"}, "x")["person"]["person_id"]
    reg.sent("alice", x)
    reg.reply("alice", "signed_up", x)
    out = reg.claim("alice", {"email": "a@example.org", "x": "@asha_example"}, "x")
    assert out["person"]["reply"] == "signed_up"
    assert reg.suppress("alice", out["person"]["person_id"])["person"]["reply"] is None


def test_import_brings_answers_in_and_a_second_import_updates_them(reg):
    def row(email, reply):
        return {"identifiers": {"email": email}, "owner": "alice", "channel": "email", "reply": reply}
    first = reg.import_rows("alice", [row("a@example.org", ""), row("b@example.org", "Signed up"), row("c@example.org", "maybe")], apply=True)
    assert [r["outcome"] for r in first["rows"]] == ["imported", "imported", "invalid"]
    assert reg.stats()["replies"] == {"none": 1, "replied": 0, "signed_up": 1}
    again = reg.import_rows("alice", [row("a@example.org", "replied"), row("b@example.org", "")], apply=True)
    assert [r["outcome"] for r in again["rows"]] == ["updated", "unchanged"]       # an empty cell erases nothing
    assert reg.stats()["replies"] == {"none": 0, "replied": 1, "signed_up": 1}


def test_a_database_from_before_this_existed_still_opens(tmp_path):
    _sent(Registry(tmp_path / "old.db"), "a@example.org")
    c = sqlite3.connect(tmp_path / "old.db")
    c.execute("ALTER TABLE persons DROP COLUMN reply")
    c.commit()
    c.close()
    reg = Registry(tmp_path / "old.db")
    assert reg.reply("alice", "replied", reg.people()[0]["person_id"])["outcome"] == "recorded"


def test_an_agent_records_and_lists_answers_and_the_csv_column_is_read(reg, tmp_path):
    from oneknock.importer import read_csv
    from oneknock.mcp_server import call_tool
    from oneknock.server import Direct
    a, agent = _sent(reg, "a@example.org"), Direct(reg, "bob")
    assert call_tool(agent, "oneknock_reply", {"reply": "replied", "person_id": a})["outcome"] == "recorded"
    assert call_tool(agent, "oneknock_list", {"reply": "replied"})["people"][0]["person_id"] == a
    f = tmp_path / "h.csv"
    f.write_text("email,channel,reply\nb@example.org,email,signed_up\n")
    assert read_csv(str(f))[0][0]["reply"] == "signed_up"


def _import(reg, reply, apply=True):
    return reg.import_rows("alice", [{"identifiers": {"email": "a@example.org"}, "owner": "alice", "channel": "email",
                                      "reply": reply}], apply=apply)


def _reply_of(reg):
    return [p["reply"] for p in reg.people()]


def test_taking_an_import_back_puts_the_reply_back(tmp_path):
    reg = Registry(tmp_path / "r.db", pepper="p")
    reg.sent("alice", reg.claim("alice", {"email": "a@example.org"}, "email")["person"]["person_id"])
    reg.reply("bob", "replied", 1)
    out = _import(reg, "signed_up")
    assert out["summary"] == {"updated": 1} and _reply_of(reg) == ["signed_up"]
    assert reg.undo_import("alice", out["import_id"]) == {"outcome": "undone", "undone": 1, "left": 0}
    assert _reply_of(reg) == ["replied"]


def test_an_import_is_left_alone_where_a_reply_was_recorded_since(tmp_path):
    reg = Registry(tmp_path / "r.db", pepper="p")
    out = _import(reg, "")
    reg.reply("bob", "replied", 1)
    assert reg.undo_import("alice", out["import_id"]) == {"outcome": "undone", "undone": 0, "left": 1}
    assert _reply_of(reg) == ["replied"]


def test_taking_a_message_back_takes_its_reply_too(tmp_path):
    reg = Registry(tmp_path / "r.db", pepper="p")
    pid = reg.claim("alice", {"email": "a@example.org"}, "email")["person"]["person_id"]
    reg.sent("alice", pid)
    reg.reply("alice", "replied", pid)
    assert reg.unsend("alice", pid)["person"]["reply"] is None


def test_an_import_does_not_touch_the_reply_to_somebody_elses_message(tmp_path):
    reg = Registry(tmp_path / "r.db", pepper="p")
    reg.sent("bob", reg.claim("bob", {"email": "a@example.org"}, "email")["person"]["person_id"])
    assert _import(reg, "signed_up")["summary"] == {"conflict": 1} and _reply_of(reg) == [None]
