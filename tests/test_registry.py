"""The registry's rules, one process, no network. Synthetic people only."""
import json
import sqlite3

import pytest

from oneknock.registry import Invalid

ASHA_EMAIL = {"email": "asha.rao@example.org"}
ASHA_LI = {"linkedin": "https://www.linkedin.com/in/asha-rao-example/"}
ASHA_X = {"x": "@example_asha"}
ASHA_NAME = {"name": "Dr Asha Rao", "org": "Example Health Pvt Ltd"}


def test_first_claim_wins_and_the_second_operator_is_told_who_has_them(reg):
    a = reg.claim("alice", ASHA_EMAIL, "email")
    b = reg.claim("bob", ASHA_EMAIL, "email")
    assert a["outcome"] == "granted"
    assert b["outcome"] == "taken"
    assert b["person"]["owner"] == "alice" and b["person"]["channel"] == "email"


def test_claiming_again_is_harmless(reg):
    reg.claim("alice", ASHA_EMAIL, "email")
    assert reg.claim("alice", ASHA_EMAIL, "email")["outcome"] == "already_yours"
    assert reg.stats()["states"]["claimed"] == 1


def test_one_person_across_channels_once_the_aliases_are_linked(reg):
    reg.claim("alice", {**ASHA_EMAIL, **ASHA_LI}, "email")
    # the other operator only knows the LinkedIn profile, written differently
    b = reg.claim("bob", {"linkedin": "linkedin.com/in/Asha-Rao-Example?trk=x", **ASHA_X}, "linkedin")
    assert b["outcome"] == "taken"
    # ...and that refused claim taught the registry her X handle
    assert reg.check(ASHA_X, viewer="bob")["verdict"] == "taken"


def test_same_name_and_organisation_stops_the_claim_for_a_person_to_look(reg):
    reg.claim("alice", {**ASHA_NAME}, "linkedin")
    b = reg.claim("bob", {**ASHA_EMAIL, "name": "Asha Rao", "org": "example health"}, "email")
    assert b["outcome"] == "possible_match" and b["person"] is None
    assert b["matches"][0]["owner"] == "alice"
    assert reg.stats()["states"]["claimed"] == 1          # nothing was reserved
    # a person decides it's a different Asha Rao
    c = reg.claim("bob", {**ASHA_EMAIL, "name": "Asha Rao", "org": "example health"}, "email",
                  override_weak=True)
    assert c["outcome"] == "granted" and c["person"]["person_id"] != b["matches"][0]["person_id"]


def test_a_name_never_links_an_email_record_to_a_name_only_record(reg):
    first = reg.claim("alice", ASHA_NAME, "linkedin")
    reg.release("alice", first["person"]["person_id"])
    again = reg.claim("bob", {**ASHA_EMAIL, **ASHA_NAME}, "email")
    assert again["outcome"] == "granted"
    assert again["person"]["person_id"] != first["person"]["person_id"]     # two records, not silently one
    assert reg.stats()["people"] == 2


def test_a_name_only_claim_meets_its_own_name_only_record(reg):
    first = reg.claim("alice", ASHA_NAME, "linkedin")
    assert reg.claim("alice", {"name": "Rao, Asha", "org": "Example Health"}, "linkedin")["outcome"] == "already_yours"
    other = reg.claim("bob", {"name": "Asha Rao", "org": "Example Health"}, "linkedin")
    assert other["outcome"] == "possible_match"
    assert other["matches"][0]["person_id"] == first["person"]["person_id"]
    assert reg.check(ASHA_NAME, viewer="bob")["verdict"] == "possible_match"
    assert reg.check(ASHA_NAME, viewer="alice")["verdict"] == "yours"
    assert reg.stats()["people"] == 1


def test_an_operator_can_say_a_lookalike_is_the_same_person(reg):
    li = reg.claim("alice", ASHA_NAME, "linkedin")["person"]["person_id"]
    b = reg.claim("bob", {**ASHA_EMAIL, **ASHA_NAME}, "email", same_as=li)
    assert b["outcome"] == "taken" and b["person"]["person_id"] == li
    assert reg.check(ASHA_EMAIL, viewer="bob")["verdict"] == "taken"      # the email is linked now
    assert reg.stats()["people"] == 1


def test_saying_different_person_is_remembered(reg):
    reg.claim("alice", ASHA_NAME, "linkedin")
    ids = {**ASHA_EMAIL, **ASHA_NAME}
    assert reg.claim("bob", ids, "email")["outcome"] == "possible_match"
    assert reg.claim("bob", ids, "email", override_weak=True)["outcome"] == "granted"
    assert reg.claim("bob", ids, "email")["outcome"] == "already_yours"   # not asked twice
    assert reg.check(ids, viewer="bob")["verdict"] == "yours"


def test_plus_tags_and_dots_are_exact_except_at_google(reg):
    reg.claim("alice", {"email": "asha.rao@example.org"}, "email")
    # a different mailbox as far as anyone can prove: dots are never collapsed, not even for review
    assert reg.claim("bob", {"email": "asharao@example.org"}, "email")["outcome"] == "granted"
    # a +tag on an unknown provider: probably her, not provably, so a person decides
    tagged = reg.claim("bob", {"email": "asha.rao+news@example.org"}, "email")
    assert tagged["outcome"] == "possible_match" and tagged["matches"][0]["owner"] == "alice"
    assert reg.check({"email": "asha.rao+news@example.org"}, viewer="bob")["verdict"] == "possible_match"
    # Google documents that these are all one mailbox
    reg.claim("alice", {"email": "not.a.real.mailbox.for.oneknock.tests@gmail.com"}, "email")
    for same in ("notarealmailboxforoneknocktests@gmail.com", "n.o.t.arealmailboxforoneknocktests+work@googlemail.com", "NotARealMailboxForOneKnockTests@Gmail.com"):
        assert reg.claim("bob", {"email": same}, "email")["outcome"] == "taken"


def test_case_and_url_decoration_do_not_make_a_new_person(reg):
    reg.claim("alice", {"email": "asha.rao@example.org", "linkedin": "in/asha-rao-example", "x": "example_asha"}, "email")
    for ids in ({"email": "Asha.Rao@Example.org"}, {"linkedin": "https://www.linkedin.com/in/Asha-Rao-Example/?x=1"},
                {"x": "https://twitter.com/EXAMPLE_asha"}):
        assert reg.claim("bob", ids, "other")["outcome"] == "taken"


def test_sent_needs_a_claim_and_only_the_holder_can_record_it(reg):
    assert reg.sent("alice", raw=ASHA_EMAIL)["outcome"] == "not_found"
    pid = reg.claim("alice", ASHA_EMAIL, "email")["person"]["person_id"]
    assert reg.sent("bob", pid)["outcome"] == "not_yours"
    done = reg.sent("alice", pid, note="batch-01")
    assert done["outcome"] == "recorded" and done["person"]["state"] == "sent" and done["person"]["sent_at"]
    assert reg.claim("bob", ASHA_EMAIL, "x")["outcome"] == "taken"


def test_a_sent_person_never_expires_but_an_unused_claim_does(reg, clock):
    sent = reg.claim("alice", ASHA_EMAIL, "email")["person"]["person_id"]
    reg.sent("alice", sent)
    reg.claim("alice", {"email": "ben@example.org"}, "email", ttl_hours=24)
    clock.forward(25)
    assert reg.claim("bob", ASHA_EMAIL, "email")["outcome"] == "taken"
    took = reg.claim("bob", {"email": "ben@example.org"}, "linkedin")
    assert took["outcome"] == "granted" and took["person"]["owner"] == "bob"


def test_the_first_holder_can_still_record_a_send_after_expiry_if_nobody_took_the_person(reg, clock):
    pid = reg.claim("alice", ASHA_EMAIL, "email", ttl_hours=1)["person"]["person_id"]
    clock.forward(2)
    assert reg.sent("alice", pid)["outcome"] == "recorded"


def test_release_frees_a_claim_but_not_a_sent_message(reg):
    pid = reg.claim("alice", ASHA_EMAIL, "email")["person"]["person_id"]
    assert reg.release("bob", pid)["outcome"] == "not_yours"
    assert reg.release("alice", pid)["outcome"] == "released"
    assert reg.claim("bob", ASHA_EMAIL, "email")["outcome"] == "granted"
    reg.sent("bob", pid)
    assert reg.release("bob", pid)["outcome"] == "already_sent"


def test_do_not_contact_blocks_everyone_and_erases_the_label(reg):
    reg.claim("alice", ASHA_EMAIL, "email", label="Asha Rao, Example Health")
    out = reg.suppress("alice", raw=ASHA_EMAIL)
    assert out["person"]["state"] == "do_not_contact" and out["person"]["label"] is None
    assert all(k["hint"] is None for k in out["person"]["known_by"])
    assert reg.claim("bob", ASHA_EMAIL, "email")["outcome"] == "do_not_contact"
    assert reg.claim("alice", ASHA_EMAIL, "email")["outcome"] == "do_not_contact"
    # someone never seen before can be suppressed too
    reg.suppress("alice", raw={"email": "stop@example.org"})
    assert reg.check({"email": "stop@example.org"})["verdict"] == "do_not_contact"


def test_a_claim_that_links_two_held_records_merges_them_and_reports_the_double_hold(reg):
    """The limit of any registry: if two operators knew one person by unrelated identifiers, both were told yes."""
    reg.claim("alice", ASHA_EMAIL, "email")
    reg.claim("bob", ASHA_X, "x")
    linked = reg.claim("bob", {**ASHA_EMAIL, **ASHA_X}, "x")
    assert linked["outcome"] == "taken" and linked["person"]["owner"] == "alice"   # the earlier claim stands
    assert reg.stats()["double_holds"] == 1
    assert reg.stats()["people"] == 1
    assert reg.check(ASHA_X, viewer="bob")["verdict"] == "taken"


def test_check_never_writes(reg):
    assert reg.check(ASHA_EMAIL)["verdict"] == "free"
    assert reg.stats()["people"] == 0
    reg.claim("alice", ASHA_EMAIL, "email")
    assert reg.check(ASHA_EMAIL, viewer="alice")["verdict"] == "yours"
    assert reg.check(ASHA_EMAIL, viewer="bob")["verdict"] == "taken"
    assert reg.check({"email": "a.rao@example.org"})["verdict"] == "free"


def test_the_database_holds_fingerprints_not_identifiers(reg, tmp_path):
    reg.claim("alice", {**ASHA_EMAIL, **ASHA_LI, **ASHA_X}, "email")
    dump = "\n".join(sqlite3.connect(reg.path).iterdump())
    for secret in ("asha.rao@example.org", "asha-rao-example", "example_asha"):
        assert secret not in dump


def test_bad_requests_are_refused(reg):
    with pytest.raises(Invalid):
        reg.claim("alice", {"name": "Asha"}, "email")              # a first name is not an identity
    with pytest.raises(Invalid):
        reg.claim("alice", ASHA_EMAIL, "carrier-pigeon")
    with pytest.raises(Invalid):
        reg.claim("", ASHA_EMAIL, "email")


def test_search_by_label_or_by_identifier_and_filter_by_owner(reg):
    reg.claim("alice", ASHA_EMAIL, "email", label="Asha Rao, Example Health")
    reg.claim("bob", {"email": "ben@example.org"}, "email", label="Ben Okoro")
    assert [p["label"] for p in reg.people(q="okoro")] == ["Ben Okoro"]
    assert [p["label"] for p in reg.people(q="ASHA.RAO@example.org")] == ["Asha Rao, Example Health"]
    assert [p["owner"] for p in reg.people(owner="alice")] == ["alice"]
    assert reg.people(state="sent") == []


def test_operator_tokens_are_stored_hashed(reg):
    token = reg.add_operator("alice")
    assert reg.authenticate(token) == "alice"
    assert reg.authenticate("ok_wrong") is None
    assert token not in "\n".join(sqlite3.connect(reg.path).iterdump())
    with pytest.raises(Invalid):
        reg.add_operator("alice")
    assert reg.remove_operator("alice") and reg.authenticate(token) is None


def test_scrub_erases_labels_and_hints_but_keeps_the_block(reg, clock):
    reg.claim("alice", ASHA_EMAIL, "email", label="Asha Rao")
    clock.forward(24 * 200)
    assert reg.scrub(182) == 1
    p = reg.people()[0]
    assert p["label"] is None and p["known_by"][0]["hint"] is None


def test_a_name_only_record_can_be_marked_sent_by_name_by_its_holder_only(reg):
    reg.claim("alice", ASHA_NAME, "linkedin")
    assert reg.sent("bob", raw=ASHA_NAME)["outcome"] == "not_found"
    assert reg.sent("alice", raw={"name": "Asha Rao", "org": "Example Health"})["outcome"] == "recorded"


def test_claiming_someone_you_already_contacted_is_not_a_go_ahead(reg):
    """Two sessions of one operator are one owner: the second must be told the message already went out."""
    pid = reg.claim("alice", ASHA_EMAIL, "email")["person"]["person_id"]
    assert reg.check(ASHA_EMAIL, viewer="alice")["verdict"] == "yours"
    reg.sent("alice", pid)
    again = reg.claim("alice", ASHA_EMAIL, "linkedin")
    assert again["outcome"] == "already_contacted" and again["person"]["channel"] == "email"
    assert reg.check(ASHA_EMAIL, viewer="alice")["verdict"] == "already_contacted"
    assert reg.sent("alice", pid, note="follow-up")["outcome"] == "recorded"      # a follow-up can still be recorded


def test_a_crowd_sharing_one_name_is_refused_not_compared(reg):
    rows = [{"identifiers": {"email": f"p{i}@example.org", "name": "Asha Rao", "org": "Example Health"},
             "owner": "alice", "channel": "email", "distinct": "yes"} for i in range(60)]
    out = reg.import_rows("alice", rows, apply=True)
    assert out["summary"]["imported"] < 60 and "leave out the name" in out["rows"][-1]["reason"]
    who = {"email": "another@example.org", "name": "Asha Rao", "org": "Example Health"}
    with pytest.raises(Invalid, match="leave out the name"):
        reg.claim("bob", who, "email")
    assert reg.claim("bob", {"email": who["email"]}, "email")["outcome"] == "granted"
    assert reg.suppress("bob", raw=dict(who, email="third@example.org"))["outcome"] == "suppressed"      # stop always works


def test_erased_text_is_gone_from_the_database_file_not_only_from_the_answers(tmp_path, clock):
    """Erasing has to hold on disk too. SQLite builds differ: without secure_delete a label set to NULL stays
    readable in the file's unused space, and old pages stay in the -wal file while other connections are open."""
    from oneknock.registry import Registry
    path = tmp_path / "registry.db"
    reg = Registry(path, clock=clock)
    other = sqlite3.connect(path)                # like another request thread: it keeps the -wal file alive
    other.execute("SELECT COUNT(*) FROM persons").fetchone()
    labels = [f"Invented Person {i:02d} of Example Org" for i in range(20)]
    for i, label in enumerate(labels):
        reg.claim("alice", {"email": f"person{i:02d}@example.org", "linkedin": f"in/person-{i:02d}-example"},
                  "email", label)

    def on_disk():
        return b"".join(p.read_bytes() for p in (path, tmp_path / "registry.db-wal") if p.exists())

    reg.suppress("bob", raw={"email": "person03@example.org"})       # do-not-contact erases one label at once
    assert labels[3].encode() not in on_disk()
    clock.forward(24)
    assert reg.scrub(0.5) == 20
    raw = on_disk()
    other.close()
    assert [label for label in labels if label.encode() in raw] == []
    assert "•••@example.org".encode() not in raw and b"in/per" not in raw
    other = sqlite3.connect(path)
    other.execute("SELECT COUNT(*) FROM persons").fetchone()
    reg.claim("leaver@example.org", {"email": "someone.new@example.org"}, "email")
    reg.sent("leaver@example.org", raw={"email": "someone.new@example.org"}, note="first batch")
    assert b"leaver@example.org" in on_disk()
    reg.forget("leaver@example.org")              # a person removed from the service: their address goes too
    assert b"leaver@example.org" not in on_disk()
    other.close()


def _people_the_slow_way(reg, state=None, owner=None, q=None, limit=200):
    """What people() promised before it filtered in SQL: every record built with _view(), then filtered."""
    from oneknock.identity import fingerprint, identify
    q = (q or "").strip()
    with reg._tx(write=False) as c:
        now = reg.clock()
        if q:
            found = {r["id"] for r in c.execute(
                "SELECT id FROM persons WHERE merged_into IS NULL AND label LIKE ? ESCAPE '\\'",
                ("%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",))}
            aliases, _ = identify({"email": q, "linkedin": q if "linkedin.com" in q.lower() else "",
                                   "x": q if q.startswith("@") or "x.com/" in q or "twitter.com/" in q else ""})
            for a in aliases:
                found |= {r["person_id"] for r in c.execute("SELECT person_id FROM aliases WHERE fp = ?",
                                                            (fingerprint(a, reg.pepper),))}
            ids = sorted(found, reverse=True)
        else:
            ids = [r["id"] for r in c.execute(
                "SELECT p.id FROM persons p LEFT JOIN holds h ON h.person_id = p.id WHERE p.merged_into IS NULL "
                "ORDER BY COALESCE(h.sent_at, h.claimed_at, p.created_at) DESC, p.id DESC")]
        out = []
        for pid in ids:
            v = reg._view(c, pid, now)
            if (state and v["state"] != state) or (owner and v["owner"] != owner):
                continue
            out.append(v)
            if len(out) >= max(1, min(int(limit), 1000)):
                break
        return out


def test_the_list_and_the_totals_filtered_in_sql_say_what_the_records_say(reg, clock):
    """people() and stats() are answered by SQL for speed; _view() is the rule. They must never disagree."""
    import random
    rnd = random.Random(26)
    who = ["alice", "bob@example.org", "carol"]
    for i in range(160):
        ids = {"email": f"p{i}@example.org"}
        if i % 3 == 0:
            ids["linkedin"] = f"in/person-{i}-x"
        if i % 5 == 0:
            ids["x"] = f"@p_{i}"
        me = rnd.choice(who)
        reg.claim(me, ids, rnd.choice(["email", "linkedin", "x", "other"]),
                  label=rnd.choice([f"Person {i} 100%_done", f"Org\\{i}", None]))
        roll = rnd.random()
        if roll < .35:
            reg.sent(me, raw=ids)
        elif roll < .45:
            reg.release(me, raw=ids)
        elif roll < .55:
            reg.suppress(rnd.choice(who), raw=ids)
        elif roll < .6:
            reg.sent(me, raw=ids)
            reg.suppress(me, raw=ids)                       # contacted, then said stop: the hold stays, hidden
        clock.forward(rnd.choice([0, 1, 30]))               # some claims end up expired, some still live
    reg.claim("alice", {"email": "p1@example.org", "linkedin": "in/person-3-x"}, "email")      # merges two records
    with pytest.raises(Invalid, match="state must be one of"):
        reg.people("contacted")                             # the dashboard's word for it; the state is "sent"
    for state in (None, "claimed", "sent", "expired", "free", "do_not_contact"):
        for owner in (None, *who, "nobody"):
            for q in (None, "Person 1", "100%_", "Org\\", "p3@example.org", "https://linkedin.com/in/person-3-x",
                      "@p_5", "zzz"):
                for limit in (200, 7):
                    assert reg.people(state, owner, q, limit) == _people_the_slow_way(reg, state, owner, q, limit), \
                        (state, owner, q, limit)
    everyone = reg.people(limit=1000)
    st = reg.stats()
    count = lambda s: sum(1 for p in everyone if p["state"] == s)      # noqa: E731
    assert st["people"] == len(everyone)
    assert st["states"] == {"claimed": count("claimed"), "sent": count("sent"),
                            "do_not_contact": count("do_not_contact"), "free": count("free"),
                            "expired": count("expired")}          # each total is what its tab in the list shows
    assert sum(st["states"].values()) == st["people"]
    for name, n in st["owners"].items():
        mine = [p for p in everyone if p["owner"] == name]
        assert n == {"claimed": sum(p["state"] == "claimed" for p in mine), "sent": sum(p["state"] == "sent" for p in mine)}
    assert sum(st["sent_by_channel"].values()) == st["states"]["sent"]
    assert st["double_holds"] >= 0
    assert "mine" not in st
    for name in (*who, "nobody"):                         # the number on the Mine tab is how many it lists
        assert reg.stats(name)["mine"] == len(reg.people(owner=name, limit=1000)), name


def test_a_new_database_file_is_readable_by_its_owner_only(tmp_path):
    """Labels and hints identify people. Outside systemd nothing sets a umask, so the file must protect itself."""
    import os
    import stat
    from oneknock.accounts import Accounts
    from oneknock.registry import Registry
    old = os.umask(0o022)                              # what a shell usually has
    try:
        reg = Registry(tmp_path / "fresh.db")
        reg.claim("alice", ASHA_EMAIL, "email", label="Asha Rao")
        keep = sqlite3.connect(tmp_path / "fresh.db")      # hold the -wal and -shm files open to look at them
        keep.execute("SELECT 1 FROM persons").fetchall()
        reg.claim("alice", ASHA_LI, "linkedin")
        for name in ("fresh.db", "fresh.db-wal", "fresh.db-shm"):
            assert stat.S_IMODE(os.stat(tmp_path / name).st_mode) == 0o600, name
        keep.close()
        acc = Accounts(tmp_path / "acc")
        project = acc.new_project(acc.add_user("owner@example.org"), "List")
        acc.registry(project).claim("owner@example.org", ASHA_EMAIL, "email")
        for path in (tmp_path / "acc", tmp_path / "acc" / "projects"):
            assert stat.S_IMODE(os.stat(path).st_mode) == 0o700, path
        for path in (tmp_path / "acc" / "accounts.db", tmp_path / "acc" / "projects" / f"{project['id']}.db"):
            assert stat.S_IMODE(os.stat(path).st_mode) == 0o600, path
        # a file that was there already keeps the permissions its operator gave it
        shared = tmp_path / "shared.db"
        Registry(shared)
        os.chmod(shared, 0o640)
        Registry(shared).claim("alice", ASHA_EMAIL, "email")
        assert stat.S_IMODE(os.stat(shared).st_mode) == 0o640
    finally:
        os.umask(old)


def test_an_address_that_cannot_be_used_stops_the_claim_instead_of_being_left_out(reg):
    """Left out, the claim would rest on the name alone: "granted" for the one asking, and "free" for a teammate who
    asks by the right address a minute later."""
    who = {"email": "ben.okoro at example.org", "name": "Ben Okoro", "org": "Sample Clinic"}
    for ask in (lambda: reg.claim("alice", who, "email"), lambda: reg.check(who, viewer="alice")):
        with pytest.raises(Invalid, match="email address"):
            ask()
    assert reg.stats()["people"] == 0
    with pytest.raises(Invalid, match="LinkedIn profile"):
        reg.claim("alice", {"email": "ben.okoro@example.org", "linkedin": "linkedin.com/company/sample-clinic"}, "linkedin")
    with pytest.raises(Invalid, match="X handle"):
        reg.check({"x": "@" + "x" * 40, "email": "ben.okoro@example.org"})
    # a name without an organisation is only ever a hint, so it is still left out with a word about it
    got = reg.claim("alice", {"email": "ben.okoro@example.org", "name": "Ben"}, "email")
    assert got["outcome"] == "granted" and got["ignored"] == ["name+org"]
    # "they said stop" is recorded on whatever is usable: it must never be refused over a second, broken field
    assert reg.suppress("bob", raw={"email": "dana.silva@example.org", "x": "not a handle!"})["outcome"] == "suppressed"
    assert reg.sent("alice", raw={"email": "ben.okoro@example.org", "linkedin": "nope nope"})["outcome"] == "recorded"


def test_a_registry_refuses_to_open_with_another_pepper(tmp_path, clock):
    """With the wrong pepper every fingerprint differs: the list looks full and everybody in it reads as free."""
    from oneknock.registry import Registry, WrongPepper
    path = tmp_path / "keyed.db"
    reg = Registry(path, pepper="one", clock=clock)
    reg.claim("alice", ASHA_EMAIL, "email")
    reg.suppress("alice", raw={"email": "ben.okoro@example.org"})
    for wrong in ("two", None, ""):
        with pytest.raises(WrongPepper, match="different ONEKNOCK_PEPPER"):
            Registry(path, pepper=wrong, clock=clock)
    again = Registry(path, pepper="one", clock=clock)
    assert again.check(ASHA_EMAIL, viewer="bob")["verdict"] == "taken"
    assert again.check({"email": "ben.okoro@example.org"}, viewer="bob")["verdict"] == "do_not_contact"
    plain = tmp_path / "plain.db"
    Registry(plain, clock=clock).claim("alice", ASHA_EMAIL, "email")
    with pytest.raises(WrongPepper):
        Registry(plain, pepper="added later", clock=clock)       # adding one later orphans every fingerprint too
    assert Registry(plain, pepper="anything", clock=clock, check_pepper=False).scrub(0) == 0      # upkeep needs no key


def test_a_registry_from_before_the_check_adopts_the_pepper_it_is_first_opened_with(tmp_path, clock):
    from oneknock.registry import Registry, WrongPepper
    path = tmp_path / "older.db"
    Registry(path, pepper="one", clock=clock).claim("alice", ASHA_EMAIL, "email")
    c = sqlite3.connect(path)
    c.execute("DROP TABLE meta")                    # as a database made by an earlier version is
    c.commit()
    c.close()
    assert Registry(path, pepper="one", clock=clock).check(ASHA_EMAIL, viewer="bob")["verdict"] == "taken"
    with pytest.raises(WrongPepper):
        Registry(path, pepper="two", clock=clock)


def test_a_note_about_a_person_goes_when_their_label_goes(reg, clock):
    reg.claim("alice", ASHA_EMAIL, "email", label="Asha Rao")
    reg.sent("alice", raw=ASHA_EMAIL, note="intro about the clinic pilot")
    reg.import_rows("alice", [{"identifiers": {"email": "ben.okoro@example.org"}, "owner": "alice", "channel": "email"}],
                    apply=True)
    notes = lambda: [r[0] for r in sqlite3.connect(reg.path).execute("SELECT note FROM touches ORDER BY id")]  # noqa: E731
    assert notes() == ["intro about the clinic pilot", "imported by alice"]
    reg.suppress("bob", raw=ASHA_EMAIL)
    assert notes() == [None, "imported by alice"]
    reg.sent("alice", raw={"email": "ben.okoro@example.org"}, note="follow-up, mentioned his move to Lagos")
    clock.forward(48)
    reg.scrub(1)
    assert notes() == [None, "imported by alice", None]


# ---- rules found by an independent review: each of these once gave a wrong answer

NAME = {"name": "Asha Rao", "org": "Example Health"}


def test_three_people_whose_handle_cell_says_none_stay_three_people(reg):
    assert reg.claim("alice", {"email": "asha.rao@example.org", "x": "none"}, "email")["outcome"] == "granted"
    assert reg.claim("bob", {"email": "ben.okoro@example.org"}, "email")["outcome"] == "granted"
    assert reg.claim("alice", {"email": "ben.okoro@example.org", "x": "None"}, "email")["outcome"] == "taken"
    assert reg.claim("carol", {"email": "chen.wei@example.org", "linkedin": "unknown", "x": "none"},
                     "email")["outcome"] == "granted"
    assert reg.stats()["people"] == 3 and reg.stats()["double_holds"] == 0


def test_someone_who_said_stop_raises_the_question_for_their_other_address_and_their_name(reg):
    reg.suppress("alice", raw={"email": "asha.rao@example.org", **NAME})         # not in the registry before
    assert reg.claim("bob", {"email": "asha.rao+news@example.org"}, "email")["outcome"] == "possible_match"
    assert reg.claim("carol", {"linkedin": "in/asha-rao-12ab", **NAME}, "linkedin")["outcome"] == "possible_match"
    assert reg.check({"email": "asha.rao+news@example.org"}, viewer="bob")["verdict"] == "possible_match"
    assert all(k["hint"] is None for p in reg.people() for k in p["known_by"])


def test_stop_by_name_reaches_the_callers_own_record_known_by_name(reg):
    one = reg.claim("alice", NAME, "linkedin", label="Asha Rao")["person"]["person_id"]
    assert reg.suppress("alice", raw=NAME)["person"]["person_id"] == one
    assert reg.stats()["people"] == 1 and reg.people()[0]["state"] == "do_not_contact"
    assert reg.sent("alice", one)["outcome"] == "do_not_contact"


def test_an_expired_claim_still_raises_the_question(reg, clock):
    """Its holder can still record a message, so a second operator must not be waved through unasked."""
    reg.claim("alice", {"email": "asha.rao@example.org", **NAME}, "email")
    clock.forward(73)
    assert reg.check({"email": "a.rao@example.org", **NAME}, viewer="bob")["verdict"] == "possible_match"
    assert reg.claim("bob", {"email": "a.rao@example.org", **NAME}, "email")["outcome"] == "possible_match"
    assert reg.sent("alice", raw={"email": "asha.rao@example.org"})["outcome"] == "recorded"


def test_a_merge_never_cuts_a_holders_own_claim_short(reg, clock):
    reg.claim("bob", {"email": "asha.rao@example.org"}, "email", ttl_hours=24)
    clock.forward(1)
    late = reg.claim("bob", {"x": "@example_asha"}, "x")["person"]["expires_at"]
    assert reg.claim("alice", {"email": "asha.rao@example.org", "x": "@example_asha"}, "email")["outcome"] == "taken"
    assert reg.check({"x": "@example_asha"}, viewer="bob")["matches"][0]["expires_at"] == late
    clock.forward(30)
    assert reg.claim("carol", {"x": "@example_asha"}, "x")["outcome"] == "taken"
    assert reg.sent("bob", raw={"x": "@example_asha"})["outcome"] == "recorded"


def test_claiming_again_never_shortens_and_the_record_shows_the_channel_the_message_went_out_on(reg, clock):
    until = reg.claim("alice", ASHA_EMAIL, "email", ttl_hours=300)["person"]["expires_at"]
    clock.forward(2)
    assert reg.claim("alice", ASHA_EMAIL, "email")["person"]["expires_at"] == until
    assert reg.sent("alice", raw=ASHA_EMAIL, channel="x")["person"]["channel"] == "x"
    assert reg.stats()["sent_by_channel"] == {"x": 1}
    assert reg.sent("alice", raw=ASHA_EMAIL, channel="linkedin", note="follow-up")["person"]["channel"] == "x"


def test_sent_with_identifiers_of_two_records_never_overlooks_a_stop_or_the_callers_own(reg):
    reg.claim("alice", ASHA_EMAIL, "email")
    reg.suppress("bob", raw=ASHA_X)
    assert reg.sent("alice", raw={**ASHA_EMAIL, **ASHA_X})["outcome"] == "do_not_contact"
    reg.claim("bob", {"email": "ben.okoro@example.org"}, "email")
    reg.claim("alice", {"x": "@example_ben"}, "x")
    assert reg.sent("alice", raw={"email": "ben.okoro@example.org", "x": "@example_ben"})["outcome"] == "recorded"
    # an identifier the holder names while recording is kept, so a teammate asking by it is refused
    reg.claim("alice", {"email": "chen.wei@example.org"}, "email")
    reg.sent("alice", raw={"email": "chen.wei@example.org", "linkedin": "in/chen-wei-77aa"}, channel="linkedin")
    assert reg.claim("bob", {"linkedin": "in/chen-wei-77aa"}, "linkedin")["outcome"] == "taken"


def test_the_claim_that_uncovers_a_double_hold_says_so(reg):
    reg.claim("alice", ASHA_EMAIL, "email")
    reg.claim("bob", ASHA_X, "x")
    got = reg.claim("alice", {**ASHA_EMAIL, **ASHA_X}, "email")
    assert got["outcome"] == "already_yours"
    assert got["double_hold"] == [{"kept": "alice", "lost": "bob", "lost_state": "claimed", "lost_channel": "x"}]
    assert "double_hold" not in reg.claim("alice", ASHA_EMAIL, "email")


def test_a_record_number_from_long_ago_still_finds_the_person_after_many_merges(reg):
    first = reg.claim("alice", {"email": "p0@example.org"}, "email")["person"]["person_id"]
    for i in range(1, 62):
        reg.claim("alice", {"email": f"p{i}@example.org"}, "email")
        reg.claim("alice", {"email": f"p{i - 1}@example.org", "x": f"@p_{i}"}, "email")
        reg.claim("alice", {"x": f"@p_{i}", "email": f"p{i}@example.org"}, "email")
    assert reg.stats()["people"] == 1
    for old in (first, 5, 60, 62):
        assert reg.sent("alice", old)["outcome"] == "recorded", old


def test_no_hint_of_a_person_comes_back_after_they_said_stop(reg):
    reg.suppress("alice", raw=ASHA_EMAIL)
    assert reg.claim("bob", {**ASHA_EMAIL, **ASHA_LI, **ASHA_NAME}, "linkedin")["outcome"] == "do_not_contact"
    reg.claim("carol", ASHA_X, "x", label="Asha Rao")
    assert reg.claim("carol", {**ASHA_EMAIL, **ASHA_X}, "x")["outcome"] == "do_not_contact"     # a merge with the stop
    assert [(p["label"], {k["hint"] for k in p["known_by"]}) for p in reg.people()] == [(None, {None})]


def test_same_as_only_takes_a_look_alike_that_was_offered(reg):
    """Any record number used to be accepted: a wrong one joined two unrelated people for good."""
    asha = reg.claim("alice", {**ASHA_EMAIL, **ASHA_NAME}, "email")["person"]["person_id"]
    reg.claim("bob", {"email": "ben.okoro@example.org"}, "email")
    with pytest.raises(Invalid, match="not a look-alike"):
        reg.claim("carol", {"email": "ben.okoro@example.org"}, "email", same_as=asha)
    assert reg.stats()["people"] == 2 and reg.sent("bob", raw={"email": "ben.okoro@example.org"})["outcome"] == "recorded"
    offered = reg.claim("carol", {"email": "a.rao@example.org", **ASHA_NAME}, "email")
    assert offered["outcome"] == "possible_match" and offered["matches"][0]["person_id"] == asha
    assert reg.claim("carol", {"email": "a.rao@example.org", **ASHA_NAME}, "email", same_as=asha)["outcome"] == "taken"
    rows = [{"identifiers": {"email": "chen.wei@example.org"}, "owner": "carol", "channel": "email", "same_as": asha}]
    assert "not a look-alike" in reg.import_rows("carol", rows)["rows"][0]["reason"]


def test_a_different_person_answer_about_a_name_is_remembered(reg):
    reg.claim("alice", NAME, "linkedin", label="Asha Rao")
    assert reg.claim("bob", NAME, "linkedin")["outcome"] == "possible_match"
    two = reg.claim("bob", NAME, "linkedin", override_weak=True)
    assert two["outcome"] == "granted"
    for _ in range(3):                           # asked again, it is bob's own record, not a new one each time
        assert reg.claim("bob", NAME, "linkedin", override_weak=True)["person"]["person_id"] == two["person"]["person_id"]
        assert reg.claim("bob", NAME, "linkedin")["outcome"] == "already_yours"
    assert reg.stats()["people"] == 2
    assert reg.claim("alice", NAME, "linkedin")["outcome"] == "already_yours"
    assert reg.sent("bob", raw=NAME)["outcome"] == "recorded" and reg.sent("alice", raw=NAME)["outcome"] == "recorded"
    row = [{"identifiers": dict(NAME), "owner": "carol", "channel": "linkedin", "distinct": "yes"}]
    assert [reg.import_rows("carol", row, apply=True)["summary"] for _ in range(3)] == [{"imported": 1}, {"unchanged": 1},
                                                                                           {"unchanged": 1}]


def test_one_mailbox_is_one_owner_however_it_is_capitalised(reg):
    assert reg.claim("alice@example.org", ASHA_EMAIL, "email")["outcome"] == "granted"
    assert reg.claim("Alice@Example.org", ASHA_EMAIL, "email")["outcome"] == "already_yours"
    assert reg.sent(" ALICE@example.org ", raw=ASHA_EMAIL)["outcome"] == "recorded"
    assert len(reg.people(owner="alice@example.org")) == 1 and list(reg.stats()["owners"]) == ["alice@example.org"]


# ---- corrections a person makes: a "sent" pressed by mistake, a claim that ran out, taking the list away

ASHA = {"email": "asha.rao@example.org"}


def test_a_sent_recorded_by_mistake_can_be_taken_back_for_a_while_by_whoever_recorded_it(reg, clock):
    """Pressing Mark sent on the wrong row left a person recorded as contacted for good, and the teammate who
    should have written to them was told Taken."""
    pid = reg.claim("alice", ASHA, "email")["person"]["person_id"]
    reg.sent("alice", pid, note="intro")
    clock.forward(0.1)
    assert reg.people()[0]["undo_until"] == reg.check(ASHA, viewer="bob")["matches"][0]["undo_until"]
    assert reg.unsend("bob", pid)["outcome"] == "not_yours"                    # only whoever recorded it
    out = reg.unsend("alice", pid)
    assert out["outcome"] == "undone" and out["person"]["state"] == "claimed" and out["person"]["sent_at"] is None
    assert out["person"]["owner"] == "alice" and out["person"]["expires_at"] is not None
    assert reg.claim("bob", ASHA, "linkedin")["outcome"] == "taken"            # the correction lets nobody else in
    assert reg.stats()["states"]["sent"] == 0 and reg.stats()["sent_by_channel"] == {}
    assert reg.unsend("alice", pid)["outcome"] == "not_yours"                  # nothing is recorded as sent now
    assert [e["action"] for e in reg.events(9) if e["actor"] == "alice"] == ["unsent", "sent", "claim:granted"]
    # sent again, and left alone: after the window it is permanent
    reg.sent("alice", pid)
    clock.forward(0.3)
    late = reg.unsend("alice", pid)
    assert late["outcome"] == "too_late" and late["person"]["state"] == "sent" and "undo_until" not in late["person"]
    assert reg.unsend("alice", 999)["outcome"] == "not_found"
    for wrong in (True, "1", 1.5, None):
        with pytest.raises(Invalid):
            reg.unsend("alice", wrong)


def test_history_and_a_stopped_person_are_never_undone(reg, clock):
    reg.import_rows("alice", [{"identifiers": ASHA, "owner": "alice", "channel": "email"}], apply=True)   # dated today
    pid = reg.people()[0]["person_id"]
    assert "undo_until" not in reg.people()[0]                                 # so the list offers no Undo for it
    assert reg.unsend("alice", pid)["outcome"] == "too_late"                   # an import is not a pressed button
    reg.sent("alice", pid, note="a follow-up")                                 # a second message changes nothing here
    assert reg.unsend("alice", pid)["outcome"] == "too_late" and reg.people()[0]["state"] == "sent"
    other = reg.claim("alice", {"x": "@example_gita"}, "x")["person"]["person_id"]
    reg.sent("alice", other)
    reg.suppress("bob", other)
    assert reg.unsend("alice", other)["outcome"] == "do_not_contact"
    assert reg.people(state="do_not_contact")[0]["person_id"] == other


def test_a_claim_that_ran_out_is_taken_up_again_by_its_record_number(reg, clock):
    pid = reg.claim("alice", ASHA, "email", ttl_hours=1)["person"]["person_id"]
    clock.forward(2)
    assert reg.people()[0]["state"] == "expired"
    assert reg.renew("bob", pid)["outcome"] == "not_yours"                     # never held by bob: he claims by address
    again = reg.renew("alice", pid)
    assert again["outcome"] == "granted" and again["person"]["state"] == "claimed" and again["person"]["owner"] == "alice"
    assert reg.claim("bob", ASHA, "email")["outcome"] == "taken"
    # a claim that is still running is never cut short by renewing it for less
    until = reg.renew("alice", pid, ttl_hours=0.5)["person"]["expires_at"]
    assert until == again["person"]["expires_at"]
    # once somebody else has taken the person, the old holder cannot take them back by number
    clock.forward(100)
    assert reg.claim("bob", ASHA, "linkedin")["outcome"] == "granted"
    assert reg.renew("alice", pid)["outcome"] == "not_yours"
    reg.sent("bob", pid)
    assert reg.renew("bob", pid)["outcome"] == "already_contacted"
    reg.suppress("alice", pid)
    assert reg.renew("bob", pid)["outcome"] == "do_not_contact"
    assert reg.renew("alice", 999)["outcome"] == "not_found"
    for wrong in (0, -1, True, "soon", float("nan"), 1000):
        with pytest.raises(Invalid):
            reg.renew("alice", pid, ttl_hours=wrong)
    freed = reg.claim("alice", {"x": "@example_gita"}, "x")["person"]["person_id"]
    reg.release("alice", freed)
    assert reg.renew("alice", freed)["outcome"] == "not_yours"                 # released: claimed afresh, by handle


def test_the_export_holds_what_the_list_holds_and_no_address(reg, clock):
    reg.claim("alice", {**ASHA, "linkedin": "in/asha-rao-example"}, "email", label="Asha Rao")
    reg.sent("alice", 1)
    reg.claim("bob", {"x": "@example_gita"}, "x", ttl_hours=1)
    reg.claim("bob", {"email": "stop@example.org"}, "email", label="Wants no mail")
    reg.suppress("bob", 3)
    reg.claim("alice", {"email": "free@example.org"}, "email")
    reg.release("alice", 4)
    clock.forward(2)
    rows = list(reg.export())
    assert rows[0] == ["record", "label", "known by", "state", "held by", "channel", "claimed at", "claim ends", "sent at",
                       "reply"]
    by = {r[0]: r for r in rows[1:]}
    assert [by[n][3] for n in (1, 2, 3, 4)] == ["sent", "expired", "do_not_contact", "free"]
    assert by[1][1] == "Asha Rao" and by[1][4:6] == ["alice", "email"] and by[1][8].startswith("2027-")
    assert "a•••@example.org" in by[1][2] and "asha.rao" not in str(rows) and "stop@example.org" not in str(rows)
    assert by[3][1] == "" and by[2][7] != "" and by[1][7] == ""
    reg.sent("alice", 1, {"email": "a.second@example.org"})                # a second address, masked like the first
    assert list(reg.export())[1][2].split(" | ").count("a•••@example.org") == 1 and "in/" in list(reg.export())[1][2]
    assert len(rows) == 5 == reg.stats()["people"] + 1


def test_a_different_person_answer_covers_only_the_likeness_it_was_given_for(reg):
    """Alice emailed asha.rao@example.org. Bob claimed a LinkedIn profile of the same name and said "a different Asha
    Rao". When he later gave that profile the address asha.rao+news@example.org, the earlier answer silenced the
    question, although the address is new evidence that the two records are one person: Bob stayed cleared, and
    Carol asking by that address was told Bob held somebody Alice had already written to."""
    name = {"name": "Asha Rao", "org": "Example Health"}
    reg.claim("alice", {"email": "asha.rao@example.org", **name}, "email")
    reg.sent("alice", 1)
    profile = {"linkedin": "in/asha-rao-99zz", **name}
    assert reg.claim("bob", profile, "linkedin")["outcome"] == "possible_match"
    assert reg.claim("bob", profile, "linkedin", override_weak=True)["outcome"] == "granted"
    assert reg.claim("bob", profile, "linkedin")["outcome"] == "already_yours"            # the name is settled
    tagged = {**profile, "email": "asha.rao+news@example.org"}
    asked = reg.claim("bob", tagged, "linkedin")
    assert asked["outcome"] == "possible_match" and asked["matches"][0]["owner"] == "alice"
    assert reg.check({"email": "asha.rao+news@example.org"}, viewer="carol")["verdict"] == "possible_match"
    # answered once more, for this likeness too, and then it is settled
    assert reg.claim("bob", tagged, "linkedin", override_weak=True)["outcome"] == "already_yours"
    assert reg.claim("bob", tagged, "linkedin")["outcome"] == "already_yours"
    with reg._tx(write=False) as c:
        assert [tuple(r) for r in c.execute("SELECT a, b, kinds FROM distinct_pairs")] == [(1, 2, "email_loose,name_org")]


def test_an_answer_from_before_likenesses_were_kept_still_stands_for_all_of_them(tmp_path, clock):
    import sqlite3
    from oneknock.registry import Registry
    path = tmp_path / "old.db"
    old = Registry(path, clock=clock)
    name = {"name": "Asha Rao", "org": "Example Health"}
    old.claim("alice", {"email": "asha.rao@example.org", **name}, "email")
    old.claim("bob", {"linkedin": "in/asha-rao-99zz", **name}, "linkedin", override_weak=True)
    c = sqlite3.connect(path)                       # as an earlier version left the table: no `kinds` column
    c.executescript("ALTER TABLE distinct_pairs RENAME TO was; CREATE TABLE distinct_pairs(a INTEGER NOT NULL, "
                    "b INTEGER NOT NULL, PRIMARY KEY (a, b)); INSERT INTO distinct_pairs SELECT a, b FROM was; DROP TABLE was;")
    c.commit(), c.close()
    reg = Registry(path, clock=clock)
    tagged = {"linkedin": "in/asha-rao-99zz", "email": "asha.rao+news@example.org", **name}
    assert reg.claim("bob", tagged, "linkedin")["outcome"] == "already_yours"     # nobody is asked again after an upgrade


def test_a_grant_over_a_teammates_lapsed_claim_says_whose_it_was(reg, clock):
    """Alice claimed Asha and let it run out. Bob was then told "granted" as if nobody had ever held her, though
    nothing says Alice never wrote. He is told, so he can ask first."""
    reg.claim("alice", ASHA, "email", ttl_hours=1)
    clock.forward(2)
    seen = reg.check(ASHA, viewer="bob")
    assert seen["verdict"] == "free" and seen["matches"][0]["state"] == "expired" and seen["matches"][0]["owner"] == "alice"
    out = reg.claim("bob", ASHA, "linkedin")
    assert out["outcome"] == "granted" and out["lapsed"]["owner"] == "alice" and out["lapsed"]["channel"] == "email"
    assert out["lapsed"]["expired_at"].startswith("2027-") and reg.events(1)[0]["detail"]["after"] == "alice"
    # taking up a claim of your own that ran out is nobody else's business
    clock.forward(100)
    again = reg.claim("bob", ASHA, "linkedin")
    assert again["outcome"] == "granted" and "lapsed" not in again
    assert "lapsed" not in reg.claim("bob", {"x": "@example_new"}, "x")


def test_search_finds_a_person_the_way_the_list_and_people_write_them(reg):
    reg.claim("alice", {"linkedin": "https://www.linkedin.com/in/Kiran-Desai-example/"}, "linkedin")
    reg.claim("alice", {"x": "@Kiran_Builds"}, "x")
    reg.claim("alice", {"email": "kiran@example.org"}, "email", label="Kiran Desai")
    for q in ("in/kiran-desai-example", "/in/kiran-desai-example", "kiran-desai-example", "KIRAN-DESAI-EXAMPLE",
              "linkedin.com/in/kiran-desai-example", "https://uk.linkedin.com/in/kiran-desai-example?utm=1"):
        assert [p["person_id"] for p in reg.people(q=q)] == [1], q
    for q in ("@kiran_builds", "kiran_builds", "x.com/kiran_builds", "https://twitter.com/Kiran_Builds"):
        assert [p["person_id"] for p in reg.people(q=q)] == [2], q
    assert [p["person_id"] for p in reg.people(q="kiran@example.org")] == [3]
    assert [p["person_id"] for p in reg.people(q="kiran des")] == [3]               # a label, by any part of it
    assert reg.people(q="kiran-desai") == [] and reg.people(q="kiran_build") == []     # a profile is matched whole
    assert [e["action"] for e in reg.events(10, action="claim:granted")] == ["claim:granted"] * 3
    assert reg.events(10, action="double_hold") == []
    for wrong in ("x; DROP", 7, ["a"]):
        with pytest.raises(Invalid):
            reg.events(10, action=wrong)


# ---- a second independent review of the rules

def test_undo_takes_back_one_thing_and_never_a_teammates_message(reg, clock):
    """Sent, a follow-up five minutes later, then undo: both messages were erased and the person was a claim again,
    for a teammate to be granted three days on. And where the record also held a teammate's message (two records
    that turned out to be one), undo left a plain claim over somebody who had heard from us."""
    pid = reg.claim("alice", ASHA, "email")["person"]["person_id"]
    reg.sent("alice", pid)
    clock.forward(0.05)
    reg.sent("alice", pid, note="follow-up")
    first = reg.unsend("alice", pid)
    assert first["outcome"] == "undone" and first["person"]["state"] == "sent"        # the follow-up went, not the message
    second = reg.unsend("alice", pid)
    assert second["outcome"] == "undone" and second["person"]["state"] == "claimed"
    # two records, two operators, one person: bob has written to them, alice has just marked hers sent by mistake
    reg.claim("bob", {"linkedin": "in/gita-menon-example"}, "linkedin")
    reg.sent("bob", 2)
    reg.claim("alice", {"x": "@example_gita"}, "x")
    reg.sent("alice", 3)
    joined = reg.claim("alice", {"x": "@example_gita", "linkedin": "in/gita-menon-example"}, "x")
    assert joined["double_hold"] and joined["person"]["state"] == "sent"
    kept = joined["person"]["owner"]
    other = "bob" if kept == "alice" else "alice"
    if kept == "alice":
        out = reg.unsend("alice", joined["person"]["person_id"])
        assert out["outcome"] == "undone" and out["person"]["state"] == "sent" and out["person"]["owner"] == "bob"
    clock.forward(100)
    assert reg.claim("carol", {"linkedin": "in/gita-menon-example"}, "email")["outcome"] == "taken", other


def test_undo_still_works_after_the_record_was_joined_with_another(reg, clock):
    """The moment "sent" was pressed was looked up under the record's old number, so one minute after pressing, an
    undo was refused as too late."""
    reg.claim("alice", {"email": "asha.rao@example.org"}, "email")
    reg.claim("alice", {"linkedin": "in/asha-rao-example"}, "linkedin")
    reg.sent("alice", 2)
    clock.forward(0.02)
    joined = reg.claim("alice", {"email": "asha.rao@example.org", "linkedin": "in/asha-rao-example"}, "email")
    pid = joined["person"]["person_id"]
    assert joined["person"]["state"] == "sent" and "undo_until" in joined["person"]
    assert reg.unsend("alice", pid)["outcome"] == "undone"
    # history has no such moment: an imported message is never undone, however fresh
    reg.import_rows("alice", [{"identifiers": {"x": "@example_gita"}, "owner": "alice", "channel": "x"}], apply=True)
    assert "undo_until" not in reg.people(q="@example_gita")[0]


def test_taking_up_a_lapsed_claim_asks_what_claiming_by_address_would_ask(reg, clock):
    """While Alice's claim was lapsed, somebody with the same address but for a +tag said stop. Claiming again by
    the address asks whether they are the same person. "Claim again" from the list did not, and granted."""
    who = {"email": "asha.rao@example.org", "name": "Asha Rao", "org": "Example Health"}
    pid = reg.claim("alice", who, "email", ttl_hours=1)["person"]["person_id"]
    clock.forward(2)
    reg.suppress("bob", raw={"email": "asha.rao+news@example.org"})
    assert reg.claim("alice", who, "email")["outcome"] == "possible_match"
    out = reg.renew("alice", pid)
    assert out["outcome"] == "possible_match" and out["matches"][0]["state"] == "do_not_contact"
    assert [p["state"] for p in reg.people() if p["person_id"] == pid] == ["expired"]   # nothing was reserved
    # with no look-alike, or one already ruled a different person, it is simply taken up again
    other = reg.claim("alice", {"email": "emeka.obi@example.org"}, "email", ttl_hours=1)["person"]["person_id"]
    clock.forward(2)
    assert reg.renew("alice", other)["outcome"] == "granted"
    assert reg.claim("alice", who, "email", override_weak=True)["outcome"] == "granted"
    clock.forward(100)
    assert reg.renew("alice", pid)["outcome"] == "granted"


def test_erasing_old_labels_is_quick_and_a_note_does_not_outlive_a_join_with_somebody_who_said_stop(reg, clock):
    import time
    with reg._tx() as c:        # twenty thousand people, the quick way
        c.executemany("INSERT INTO persons(id, label, created_at) VALUES (?, ?, ?)",
                      [(i, f"Person {i}", clock() - 9e6) for i in range(1, 20001)])
        c.executemany("INSERT INTO aliases(person_id, kind, fp, strong, hint, created_at) VALUES (?, 'email', ?, 1, 'p•••@example.org', 0)",
                      [(i, f"fp{i}") for i in range(1, 20001)])
        c.executemany("INSERT INTO touches(person_id, owner, channel, note, at) VALUES (?, 'alice', 'email', 'a note', 0)",
                      [(i,) for i in range(1, 20001)])
    began = time.perf_counter()
    assert reg.scrub(30) == 20000
    assert time.perf_counter() - began < 5              # it took 18 seconds, with the write lock held throughout
    with reg._tx(write=False) as c:
        assert c.execute("SELECT COUNT(*) n FROM persons WHERE label IS NOT NULL").fetchone()["n"] == 0
        assert c.execute("SELECT COUNT(*) n FROM aliases WHERE hint IS NOT NULL").fetchone()["n"] == 0
        assert c.execute("SELECT COUNT(*) n FROM touches WHERE note IS NOT NULL").fetchone()["n"] == 0
    a = reg.claim("alice", {"email": "note@example.org"}, "email")["person"]["person_id"]
    reg.sent("alice", a, note="met at the conference")
    reg.suppress("bob", raw={"linkedin": "in/note-example"})
    reg.claim("carol", {"email": "note@example.org", "linkedin": "in/note-example"}, "email")
    with reg._tx(write=False) as c:
        assert [r["note"] for r in c.execute("SELECT note FROM touches WHERE note IS NOT NULL")] == []


def test_saying_stop_twice_by_name_adds_nobody(reg):
    who = {"name": "Dana Silva", "org": "Mock Bio"}
    first = reg.suppress("alice", raw=who)["person"]["person_id"]
    assert reg.suppress("bob", raw=who)["person"]["person_id"] == first and reg.stats()["people"] == 1
    assert reg.claim("carol", who, "email")["outcome"] == "possible_match"        # and a claim by that name is still asked
    assert reg.suppress("bob", raw={**who, "email": "dana@example.org"})["person"]["person_id"] != first    # an address is its own record


# ---- an import can be taken back

def _history(*people, owner="alice"):
    return [{"identifiers": ids, "owner": owner, "channel": "email", "label": label} for ids, label in people]


def test_a_whole_import_can_be_taken_back_and_each_person_is_as_they_were_before(reg, clock):
    """An import was final. The wrong file, or a file read the wrong way, left every person in it recorded as
    contacted for good, and the whole team was told Taken."""
    reg.claim("alice", {"email": "mine@example.org"}, "email")                         # alice's own unused claim
    reg.claim("bob", {"email": "bobs@example.org"}, "email")                           # bob's unused claim
    reg.claim("carol", {"email": "carols@example.org"}, "email")
    reg.sent("carol", 3)                                                               # carol really wrote to this one
    reg.claim("alice", {"x": "@example_free"}, "x")
    reg.release("alice", 4)                                                            # known, and free
    before = (reg.stats(), list(reg.export()))
    out = reg.import_rows("alice", _history(({"email": "new@example.org", "linkedin": "in/new-example"}, "New Person"),
                                            ({"email": "mine@example.org"}, None), ({"email": "bobs@example.org"}, None),
                                            ({"email": "carols@example.org", "x": "@carols_other"}, None),
                                            ({"x": "@example_free"}, "Now labelled")), apply=True)
    assert out["summary"] == {"imported": 3, "updated": 1, "conflict": 1} and out["import_id"] == 1
    assert reg.stats()["double_holds"] == 1                     # bob's unused claim met alice's earlier message
    assert reg.claim("dave", {"linkedin": "in/new-example"}, "email")["outcome"] == "taken"
    assert [i["import_id"] for i in reg.imports("alice")] == [1] and reg.imports("bob") == []
    assert reg.undo_import("bob", 1)["outcome"] == "not_yours"
    back = reg.undo_import("alice", 1)
    assert back == {"outcome": "undone", "undone": 5, "left": 0}
    after = (reg.stats(), list(reg.export()))
    assert after == before                                  # the list is exactly what it was, the warning gone with it
    assert reg.imports("alice") == []
    assert reg.claim("dave", {"linkedin": "in/new-example"}, "email")["outcome"] == "granted"      # nobody is left blocked
    assert reg.claim("dave", {"x": "@carols_other"}, "x")["outcome"] == "granted"                  # nor wrongly joined
    assert reg.undo_import("alice", 1)["outcome"] == "too_late"                                    # once
    assert reg.undo_import("alice", 99)["outcome"] == "not_found"
    assert [e["action"] for e in reg.events(30) if e["action"].startswith("import")] == ["import_undone", "import"]


def test_taking_an_import_back_leaves_what_has_happened_since_and_every_stop(reg, clock):
    out = reg.import_rows("alice", _history(({"email": "a@example.org"}, None), ({"email": "b@example.org"}, None),
                                            ({"email": "c@example.org"}, None), ({"email": "d@example.org"}, None))
                          + [{"identifiers": {"email": "stop@example.org"}, "owner": "alice", "channel": "email", "stop": True}],
                          apply=True)
    ids = {p["known_by"][0]["hint"][0]: p["person_id"] for p in reg.people() if p["state"] == "sent"}
    reg.sent("alice", ids["a"], note="a follow-up")                                    # something recorded since
    reg.suppress("bob", ids["b"])                                                      # said stop since
    reg.claim("alice", {"email": "c@example.org", "linkedin": "in/c-example"}, "email")
    reg.claim("alice", {"x": "@c_other"}, "x")
    reg.claim("alice", {"linkedin": "in/c-example", "x": "@c_other"}, "x")             # joined with another record since
    clock.forward(0.5)
    back = reg.undo_import("alice", out["import_id"])
    assert back["outcome"] == "undone" and back["undone"] == 1 and back["left"] == 3
    states = {p["person_id"]: p["state"] for p in reg.people()}
    assert states[ids["a"]] == "sent" and states[ids["b"]] == "do_not_contact"
    assert reg.check({"email": "d@example.org"}, viewer="bob")["verdict"] == "free"
    assert reg.check({"email": "stop@example.org"}, viewer="bob")["verdict"] == "do_not_contact"   # a stop is never taken back
    assert sum(reg.stats()["states"].values()) == reg.stats()["people"]
    # after the hour it stays
    late = reg.import_rows("alice", _history(({"email": "e@example.org"}, None)), apply=True)
    clock.forward(1.1)
    assert reg.undo_import("alice", late["import_id"])["outcome"] == "too_late"
    assert reg.check({"email": "e@example.org"}, viewer="bob")["verdict"] == "taken"
    # a preview keeps no record and has nothing to take back
    assert "import_id" not in reg.import_rows("alice", _history(({"email": "f@example.org"}, None)))
    for wrong in (True, "1", None, 1.5):
        with pytest.raises(Invalid):
            reg.undo_import("alice", wrong)


def test_a_person_in_two_rows_of_a_file_is_taken_back_whole_or_left_whole(reg, clock):
    """Row by row, the second row's identifiers went and the first row's message stayed: somebody recorded as
    contacted and known by nothing, whom a teammate would then be granted."""
    rows = _history(({"email": "twice@example.org"}, None), ({"email": "twice@example.org", "linkedin": "in/twice-example"}, None),
                    ({"email": "once@example.org"}, None))
    first = reg.import_rows("alice", rows, apply=True)
    assert first["summary"] == {"imported": 2, "updated": 1}
    pid = reg.people(q="twice@example.org")[0]["person_id"]
    reg.sent("alice", pid, note="a follow-up")
    assert reg.undo_import("alice", first["import_id"]) == {"outcome": "undone", "undone": 1, "left": 1}
    assert reg.claim("bob", {"linkedin": "in/twice-example"}, "linkedin")["outcome"] == "taken"       # both rows stand
    assert reg.claim("bob", {"email": "twice@example.org"}, "email")["outcome"] == "taken"
    assert reg.claim("bob", {"email": "once@example.org"}, "email")["outcome"] == "granted"
    # and with nothing recorded since, both rows go
    second = reg.import_rows("alice", _history(({"x": "@example_two"}, "Two Rows"),
                                               ({"x": "@example_two", "email": "two@example.org"}, None)), apply=True)
    assert reg.undo_import("alice", second["import_id"]) == {"outcome": "undone", "undone": 1, "left": 0}
    assert reg.check({"email": "two@example.org"}, viewer="bob")["verdict"] == "free"
    assert reg.check({"x": "@example_two"}, viewer="bob")["verdict"] == "free"
    assert not [p for p in reg.people() if p["label"] == "Two Rows"]


def test_somebody_a_later_import_names_too_stays_when_the_earlier_one_is_taken_back(reg, clock):
    """The file read wrongly, then the corrected file, then "take the first one back": whoever the corrected file
    also names has been contacted, and the rest have not."""
    wrong = reg.import_rows("alice", _history(({"email": "a@example.org"}, None), ({"email": "b@example.org"}, None),
                                              ({"email": "c@example.org"}, None)), apply=True)
    right = reg.import_rows("alice", _history(({"email": "a@example.org"}, None)), apply=True)
    assert right["summary"] == {"unchanged": 1}
    assert [i["import_id"] for i in reg.imports("alice")] == [right["import_id"], wrong["import_id"]]
    assert reg.undo_import("alice", wrong["import_id"]) == {"outcome": "undone", "undone": 2, "left": 1}
    seen = lambda who: reg.check({"email": f"{who}@example.org"}, viewer="bob")["verdict"]       # noqa: E731
    assert [seen(w) for w in "abc"] == ["taken", "free", "free"]
    # taking the later one back first, and then the earlier, clears everybody
    one = reg.import_rows("alice", _history(({"email": "d@example.org"}, None)), apply=True)
    two = reg.import_rows("alice", _history(({"email": "d@example.org", "x": "@example_d"}, None)), apply=True)
    assert reg.undo_import("alice", two["import_id"]) == {"outcome": "undone", "undone": 1, "left": 0}
    assert reg.check({"x": "@example_d"}, viewer="bob")["verdict"] == "free" and seen("d") == "taken"
    assert reg.undo_import("alice", one["import_id"]) == {"outcome": "undone", "undone": 1, "left": 0}
    assert seen("d") == "free"


def test_taking_an_import_back_never_reuses_a_number_and_survives_somebody_leaving(reg, clock):
    out = reg.import_rows("alice", _history(({"email": "gone@example.org"}, "Gone Soon")), apply=True)
    gone = out["rows"][0]["person_id"]
    reg.undo_import("alice", out["import_id"])
    fresh = reg.claim("bob", {"email": "fresh@example.org"}, "email")["person"]["person_id"]
    assert fresh != gone                                        # a teammate's open page may still speak of that number
    assert reg.sent("alice", gone)["outcome"] == "not_found" and reg.suppress("bob", gone)["outcome"] == "not_found"
    with pytest.raises(Invalid):
        reg.claim("bob", {"name": "Gone Soon", "org": "Example"}, "email", same_as=gone)
    # Bob's unused claim was taken over by Alice's import; Bob leaves the service; Alice takes the import back
    reg.claim("bob", {"email": "held@example.org"}, "email")
    theirs = reg.import_rows("alice", _history(({"email": "held@example.org"}, None)), apply=True)
    mine = reg.import_rows("bob", _history(({"email": "bobs-own@example.org"}, None), owner="bob"), apply=True)
    reg.forget("bob", "former member")
    assert reg.undo_import("former member", mine["import_id"])["outcome"] == "too_late"      # nobody can, as him
    assert reg.undo_import("alice", theirs["import_id"])["outcome"] == "undone"
    held = reg.people(q="held@example.org")[0]
    assert (held["state"], held["owner"]) == ("claimed", "former member")
    assert "bob" not in json.dumps([reg.stats(), list(reg.export()), reg.events(100)])


def test_a_nearly_full_disk_refuses_what_grows_and_still_records_stop_and_the_first_sent(reg, monkeypatch):
    """A disk that fills up fails every write. Before that point claims and imports are refused with a reason,
    while "stop" and the message on a claim already made are still recorded: they are what the rule rests on."""
    import oneknock.registry as registry
    pid = reg.claim("alice", ASHA, "email")["person"]["person_id"]
    monkeypatch.setattr(registry, "MIN_FREE_BYTES", 1 << 62)
    for grows in (lambda: reg.claim("bob", {"email": "new@example.org"}, "email"),
                  lambda: reg.import_rows("alice", _history(({"email": "old@example.org"}, None)), apply=True)):
        with pytest.raises(registry.Full, match="disk is nearly full"):
            grows()
    assert reg.sent("alice", pid)["outcome"] == "recorded"                      # the claim was made: its message counts
    with pytest.raises(registry.Full):
        reg.sent("alice", pid, note="a follow-up")
    assert reg.suppress("bob", raw={"email": "stop@example.org"})["outcome"] == "suppressed"
    assert reg.check({"email": "stop@example.org"}, viewer="alice")["verdict"] == "do_not_contact"
    assert reg.stats()["people"] == 2
    monkeypatch.undo()
    assert reg.claim("bob", {"email": "new@example.org"}, "email")["outcome"] == "granted"


def test_what_an_import_wrote_is_kept_only_while_it_can_be_taken_back(reg, clock):
    out = reg.import_rows("alice", _history(({"email": "a@example.org"}, None), ({"email": "b@example.org"}, None)), apply=True)
    count = lambda: sqlite3.connect(reg.path).execute("SELECT COUNT(*) FROM import_log").fetchone()[0]     # noqa: E731
    assert count() == 2 and reg.imports("alice")[0]["minutes_left"] == 60
    clock.forward(0.5)
    reg.claim("bob", {"email": "c@example.org"}, "email")
    assert count() == 2 and reg.imports("alice")[0]["minutes_left"] == 30
    clock.forward(0.6)
    assert reg.imports("alice") == []
    reg.claim("bob", {"email": "d@example.org"}, "email")                       # any claim after the hour clears them
    assert count() == 0 and reg.undo_import("alice", out["import_id"])["outcome"] == "too_late"
    # an import with nothing to take back (opt-outs only) is not offered
    stops = reg.import_rows("alice", [{"identifiers": {"email": "s@example.org"}, "owner": "alice", "channel": "email",
                                       "stop": True}], apply=True)
    assert "import_id" not in stops and reg.imports("alice") == []


def test_taking_an_import_back_never_narrows_a_stop(reg, clock):
    """Whoever is on do-not-contact keeps every identifier the import gave them. Taking it away again lost a stop:
    an opt-out row further down the file, or a teammate's "Said stop" an hour later, that named the person by one
    of those identifiers and so added nothing of its own."""
    reg.suppress("bob", raw={"email": "before@example.org"})
    stop = {"identifiers": {"email": "optout@example.org", "linkedin": "in/optout-example"}, "owner": "alice",
            "channel": "email", "stop": True}
    out = reg.import_rows("alice", [stop] + _history(
        ({"email": "optout@example.org", "x": "@example_optout"}, None),          # the same person, further down
        ({"email": "before@example.org", "x": "@example_before"}, None),          # said stop before the import
        ({"email": "plain@example.org"}, None)), apply=True)
    assert out["summary"] == {"do_not_contact": 3, "imported": 1}
    verdict = lambda **ids: reg.check(ids, viewer="carol")["verdict"]             # noqa: E731
    assert verdict(x="@example_before") == verdict(x="@example_optout") == "do_not_contact"
    assert reg.suppress("carol", raw={"x": "@example_before"})["outcome"] == "suppressed"       # a stop given by it since
    assert reg.undo_import("alice", out["import_id"]) == {"outcome": "undone", "undone": 1, "left": 0}
    assert verdict(email="optout@example.org") == verdict(linkedin="in/optout-example") == "do_not_contact"
    assert verdict(email="before@example.org") == verdict(x="@example_before") == "do_not_contact"
    assert verdict(x="@example_optout") == "do_not_contact" and verdict(email="plain@example.org") == "free"
    assert reg.stats()["states"] == {"claimed": 0, "sent": 0, "do_not_contact": 2, "free": 0, "expired": 0}
    # the same, when the opt-out row comes after the row that taught the registry the other identifiers
    later = reg.import_rows("alice", _history(({"email": "late@example.org", "linkedin": "in/late-example"}, None))
                            + [dict(stop, identifiers={"email": "late@example.org"}),
                               dict(stop, identifiers={"linkedin": "in/late-example"})], apply=True)
    assert reg.undo_import("alice", later["import_id"]) == {"outcome": "undone", "undone": 0, "left": 1}
    assert verdict(email="late@example.org") == verdict(linkedin="in/late-example") == "do_not_contact"


def test_undo_sent_never_takes_back_what_an_import_recorded(reg, clock):
    """A message pressed by hand and one from the holder's own history, on records that turned out to be one
    person: two undos took both back, and the person was a claim that would lapse."""
    hand = reg.claim("alice", {"x": "@example_asha"}, "x")["person"]["person_id"]
    reg.sent("alice", hand)
    clock.forward(0.02)
    reg.import_rows("alice", _history(({"email": "asha.rao@example.org"}, None)), apply=True)
    joined = reg.claim("alice", {"x": "@example_asha", "email": "asha.rao@example.org"}, "x")
    assert joined["outcome"] == "already_contacted" and "undo_until" in joined["person"]
    back = reg.unsend("alice", hand)
    assert back["outcome"] == "undone" and back["person"]["state"] == "sent"      # history says they were contacted
    assert reg.unsend("alice", hand)["outcome"] == "too_late"
    clock.forward(100)
    assert reg.claim("bob", {"x": "@example_asha"}, "x")["outcome"] == "taken"


@pytest.mark.parametrize("ask", [
    lambda reg: reg.claim("bob", ASHA, "email"),
    lambda reg: reg.check(ASHA, viewer="bob"),
    lambda reg: reg.import_rows("bob", [{"identifiers": ASHA, "owner": "bob", "channel": "email"}], apply=True)],
    ids=["claim", "check", "import"])
def test_a_list_deleted_while_somebody_is_in_the_middle_of_it_is_gone_not_broken(reg, monkeypatch, ask):
    """A project's owner deletes it while a teammate's request is being worked on. SQLite fails in words of its own
    ("disk I/O error"), and the teammate was told "internal error" instead of that the project is gone."""
    import os

    from oneknock.registry import Gone, Registry
    reg.claim("alice", ASHA, "email")

    def fails(c, fps):
        raise sqlite3.OperationalError("disk I/O error")

    def deleted_meanwhile(c, fps):
        for end in ("", "-wal", "-shm"):
            if os.path.exists(reg.path + end):
                os.unlink(reg.path + end)
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(Registry, "_matches", staticmethod(fails))
    with pytest.raises(sqlite3.OperationalError):           # the file is there: a real fault is still said as one
        ask(reg)
    monkeypatch.setattr(Registry, "_matches", staticmethod(deleted_meanwhile))
    with pytest.raises(Gone):
        ask(reg)
    assert not os.path.exists(reg.path)                     # and nothing made an empty list in its place


def test_checking_somebody_known_by_two_records_asks_only_what_claiming_would_ask(reg):
    """Their address was on one record and their profile on another, and a look-alike had been ruled out for the
    first. Claiming them went through; "Just check" said possible match."""
    who = {"name": "Asha Rao", "org": "Example Health"}
    reg.claim("bob", {"email": "other.asha@example.org", **who}, "email")
    mine = reg.claim("alice", {"email": "asha.rao@example.org", **who}, "email", override_weak=True)["person"]["person_id"]
    reg.claim("alice", {"linkedin": "in/asha-rao-example"}, "linkedin")
    reg.release("alice", mine), reg.release("alice", mine + 1)
    both = {"email": "asha.rao@example.org", "linkedin": "in/asha-rao-example", **who}
    assert reg.check(both, viewer="alice")["verdict"] == "free"
    assert reg.claim("alice", both, "email")["outcome"] == "granted"
