"""History import: preview first, idempotent, never merges. The CSVs in fixtures/ are invented."""
from pathlib import Path

import pytest

from oneknock.importer import parse_csv, read_csv

FX = Path(__file__).parent / "fixtures"


def _load(name, **kw):
    rows, skipped = read_csv(str(FX / name), **kw)
    for r in rows:
        r.pop("line")
    return rows, skipped


def test_reading_a_ledger_style_csv_keeps_sent_rows_and_leaves_queued_ones_out():
    rows, skipped = _load("history_email.csv", default_channel="email", default_owner="alice")
    assert len(rows) == 3 and len(skipped) == 1 and "queued" in skipped[0]["reason"]
    assert rows[0]["sent_at"] == "2026-12-01" and rows[0]["owner"] == "alice" and rows[0]["channel"] == "email"
    assert rows[0]["identifiers"]["org"] == "Example Health"


def test_preview_writes_nothing_and_says_exactly_what_apply_then_does(reg):
    rows, _ = _load("history_email.csv", default_channel="email", default_owner="alice")
    preview = reg.import_rows("alice", rows)
    assert preview["applied"] is False and preview["summary"] == {"imported": 3}
    assert reg.stats()["people"] == 0
    applied = reg.import_rows("alice", rows, apply=True)
    assert applied["summary"] == preview["summary"]
    assert reg.stats()["states"]["sent"] == 3
    assert reg.people(q="asha.rao@example.org")[0]["sent_at"].startswith("2026-12-01")


def test_importing_the_same_file_again_changes_nothing(reg):
    rows, _ = _load("history_email.csv", default_channel="email", default_owner="alice")
    reg.import_rows("alice", rows, apply=True)
    before = reg.stats()
    again = reg.import_rows("alice", rows, apply=True)
    assert again["summary"] == {"unchanged": 3}
    assert reg.stats() == before
    # name-only rows are idempotent too
    li, _ = _load("history_linkedin.csv", default_channel="linkedin", default_owner="bob")
    first = reg.import_rows("bob", li, apply=True)
    assert reg.import_rows("bob", li, apply=True)["summary"].get("imported") is None
    assert reg.stats()["people"] == before["people"] + first["summary"].get("imported", 0)


def test_cross_channel_lookalikes_go_to_review_and_are_never_merged(reg):
    email, _ = _load("history_email.csv", default_channel="email", default_owner="alice")
    reg.import_rows("alice", email, apply=True)
    li, skipped = _load("history_linkedin.csv", default_channel="linkedin", default_owner="bob")
    assert len(skipped) == 1                                    # "pending" is not history
    out = reg.import_rows("bob", li, apply=True)
    by_row = {r["row"]: r for r in out["rows"]}
    # Asha Rao: same name and organisation as alice's email record, nothing proves it
    assert by_row[1]["outcome"] == "review" and by_row[1]["matches"][0]["owner"] == "alice"
    # Emeka Obi: nobody like him yet
    assert by_row[2]["outcome"] == "imported"
    # Dana Silva: has a profile URL, but still only the name in common with alice's email record
    assert by_row[3]["outcome"] == "review"
    assert reg.stats()["people"] == 4                           # three emails + Emeka; no merge, no new look-alike
    assert reg.stats()["double_holds"] == 0


def test_a_reviewed_row_is_settled_with_same_as_or_distinct(reg):
    email, _ = _load("history_email.csv", default_channel="email", default_owner="alice")
    reg.import_rows("alice", email, apply=True)
    li, _ = _load("history_linkedin.csv", default_channel="linkedin", default_owner="bob")
    first = reg.import_rows("bob", li)
    asha = first["rows"][0]["matches"][0]["person_id"]
    li[0]["same_as"] = str(asha)          # a person looked: it is her
    li[2]["distinct"] = "yes"             # a different Dana Silva
    out = reg.import_rows("bob", li, apply=True)
    assert [r["outcome"] for r in out["rows"]] == ["conflict", "imported", "imported"]
    assert "alice already contacted" in out["rows"][0]["reason"]
    # and again: nothing moves, the decision about Dana is remembered even without the column
    li[2]["distinct"] = None
    again = reg.import_rows("bob", li, apply=True)
    assert [r["outcome"] for r in again["rows"]] == ["conflict", "unchanged", "unchanged"]


def test_strong_identifier_conflict_between_operators_is_reported_not_overwritten(reg):
    reg.import_rows("alice", [{"identifiers": {"x": "@example_emeka"}, "owner": "alice", "channel": "x",
                              "sent_at": "2026-11-30"}], apply=True)
    rows, _ = _load("history_x.csv", default_channel="x")
    out = reg.import_rows("bob", rows, apply=True)
    assert [r["outcome"] for r in out["rows"]] == ["conflict", "imported", "invalid"]
    p = reg.people(q="@example_emeka")[0]
    assert p["owner"] == "alice" and p["sent_at"].startswith("2026-11-30")


def test_a_row_naming_identifiers_of_two_records_is_reviewed_not_merged(reg):
    reg.claim("alice", {"email": "asha.rao@example.org"}, "email")
    reg.claim("bob", {"x": "@example_asha"}, "x")
    out = reg.import_rows("alice", [{"identifiers": {"email": "asha.rao@example.org", "x": "@example_asha"},
                                    "owner": "alice", "channel": "email", "sent_at": "2026-12-01"}], apply=True)
    assert out["rows"][0]["outcome"] == "review" and len(out["rows"][0]["matches"]) == 2
    assert reg.stats()["people"] == 2


def test_import_turns_the_importers_own_claim_into_sent_and_respects_do_not_contact(reg):
    reg.claim("alice", {"email": "asha.rao@example.org"}, "email")
    reg.suppress("alice", raw={"email": "ben.okoro@example.org"})
    rows, _ = _load("history_email.csv", default_channel="email", default_owner="alice")
    out = reg.import_rows("alice", rows, apply=True)
    assert [r["outcome"] for r in out["rows"]] == ["updated", "do_not_contact", "imported"]


def test_rows_without_owner_or_channel_are_invalid_not_guessed(reg):
    rows, _ = _load("history_email.csv")
    assert reg.import_rows("alice", rows)["summary"] == {"invalid": 3}


def test_a_file_with_no_identifier_column_is_refused(tmp_path):
    f = tmp_path / "x.csv"
    f.write_text("segment,country\nfounder,India\n")
    with pytest.raises(ValueError):
        read_csv(str(f))


# ---- files as spreadsheets really save them

PEOPLE = [("Email", "Full Name", "Company", "Status", "Date"),
          ("zoe.mueller@example.org", "Zoë Müller", "Beispiel GmbH", "sent", "21/12/2026"),
          ("hana.ito@example.org", "Hana Ito", "Sample Clinic", "emailed", "03/04/2026"),
          ("jo.lee@example.org", "Jo Lee", "Demo Labs", "sent", "Dec 5, 2026")]


def _write(path, encoding, delimiter, rows=PEOPLE):
    import csv
    with open(path, "w", encoding=encoding, newline="") as f:
        csv.writer(f, delimiter=delimiter).writerows(rows)
    return str(path)


def test_the_same_list_reads_alike_whatever_the_spreadsheet_saved_it_as(tmp_path):
    files = [_write(tmp_path / "a.csv", "utf-8", ","), _write(tmp_path / "b.csv", "utf-8-sig", ","),
             _write(tmp_path / "c.csv", "utf-16", "\t"), _write(tmp_path / "d.csv", "cp1252", ";"),
             _write(tmp_path / "e.csv", "utf-16-le", ";")]
    read = [read_csv(f, "email", "alice") for f in files]
    assert all(r == read[0] for r in read)
    rows, skipped = read[0]
    assert [r["identifiers"]["name"] for r in rows] == ["Zoë Müller", "Hana Ito", "Jo Lee"] and skipped == []
    # 21/12 can only be day first, so 03/04 in the same file is the third of April; a month's name needs no help
    assert [r["sent_at"] for r in rows] == ["2026-12-21", "2026-04-03", "2026-12-05"]
    assert not any("warnings" in r for r in rows)


def test_a_date_that_could_mean_two_days_is_reported_not_guessed(tmp_path):
    rows = [PEOPLE[0], PEOPLE[2],                                              # 03/04/2026 and nothing to settle it
            ("chen.wei@example.org", "Chen Wei", "Demo Labs", "sent", "2026-12-01T09:30:00Z"),
            ("dana.silva@example.org", "Dana Silva", "Mock Bio", "sent", ""), ("", "", "", "", ""),
            ("emeka.obi@example.org", "Emeka Obi", "Test Diagnostics", "sent", "2026-02-31")]
    got, _ = read_csv(_write(tmp_path / "f.csv", "utf-8", ",", rows), "email", "alice")
    assert [r["sent_at"] for r in got] == [None, "2026-12-01T09:30:00+00:00", None, None]      # the blank line is gone
    assert ["warnings" in r for r in got] == [True, False, False, True]
    assert "03/04/2026" in got[0]["warnings"][0] and "2026-02-31" in got[3]["warnings"][0]
    # an impossible day still shows which number is the day, but is not itself a date
    rows = [PEOPLE[0], PEOPLE[2], ("ben.okoro@example.org", "Ben Okoro", "Sample Clinic", "sent", "31/02/2026")]
    got, _ = read_csv(_write(tmp_path / "g.csv", "utf-8", ",", rows), "email", "alice")
    assert [r["sent_at"] for r in got] == ["2026-04-03", None] and ["warnings" in r for r in got] == [False, True]


def test_an_empty_file_says_so(tmp_path):
    (tmp_path / "empty.csv").write_bytes(b"")
    with pytest.raises(ValueError, match="empty"):
        read_csv(str(tmp_path / "empty.csv"))
    (tmp_path / "head.csv").write_text("email,name\n")
    assert read_csv(str(tmp_path / "head.csv"), "email", "alice") == ([], [])


def test_an_import_says_what_it_left_out_of_a_row_and_never_dates_a_message_in_the_future(reg, clock):
    rows = [{"identifiers": {"email": "asha.rao at example.org", "name": "Asha Rao", "org": "Example Health"},
             "owner": "alice", "channel": "email", "sent_at": "2026-12-01"},
            {"identifiers": {"email": "ben.okoro@example.org", "name": "Ben"}, "owner": "alice", "channel": "email",
             "sent_at": "2999-01-01"},
            {"identifiers": {"email": " chen.wei@example.org, "}, "owner": "alice", "channel": "email"}]
    out = reg.import_rows("alice", rows, apply=True)
    # an address that can't be used stops the row: recorded under her name alone, a teammate asking by the right
    # address would be told she is free
    assert [r["outcome"] for r in out["rows"]] == ["invalid", "imported", "imported"]
    assert "email address" in out["rows"][0]["reason"] and reg.stats()["people"] == 2
    assert out["rows"][1]["notes"] == ["not usable and left out: name+org",
                                       "the date is in the future; today's date is recorded instead"]
    ben = reg.check({"email": "ben.okoro@example.org"}, viewer="bob")["matches"][0]
    assert ben["sent_at"].startswith("2027")                                  # the test clock's today, not 2999
    assert "notes" not in out["rows"][2]                                       # a stray comma is not part of an address
    assert reg.check({"email": "chen.wei@example.org"}, viewer="bob")["verdict"] == "taken"


def test_a_malformed_row_is_an_invalid_row_not_a_crash(reg):
    rows = ["not a row", None, 7, {"identifiers": "asha.rao@example.org", "owner": "alice", "channel": "email"},
            {"identifiers": {"email": "a@example.org"}, "owner": 5, "channel": "email"},
            {"identifiers": {"email": "a@example.org"}, "owner": "alice", "channel": ["email"]},
            {"identifiers": {"email": 12}, "owner": "alice", "channel": "email"},
            {"identifiers": {"email": "a@example.org"}, "owner": "alice", "channel": "email", "sent_at": {"y": 2026}},
            {"identifiers": {"email": "fine@example.org"}, "owner": "alice", "channel": "email", "_reason": ["x"]}]
    out = reg.import_rows("alice", rows, apply=True)
    assert [r["outcome"] for r in out["rows"]] == ["invalid"] * 8 + ["imported"]
    assert all(isinstance(r["reason"], str) and r["reason"] for r in out["rows"][:8])


def test_a_file_longer_than_one_request_goes_up_in_parts(served, tmp_path, monkeypatch, capsys):
    from oneknock import cli
    base, reg = served
    f = tmp_path / "long.csv"
    f.write_text("email\n" + "".join(f"person{i}@example.org\n" for i in range(7)))
    monkeypatch.setattr(cli, "CHUNK", 3)
    monkeypatch.setenv("ONEKNOCK_URL", base)
    monkeypatch.setenv("ONEKNOCK_OPERATOR", "alice")
    monkeypatch.delenv("ONEKNOCK_TOKEN", raising=False)
    args = ["import", str(f), "--channel", "email", "--owner", "alice"]
    assert cli.main(args) == 0
    preview = capsys.readouterr().out
    assert "imported        7" in preview and "previewed in 3 parts" in preview and reg.stats()["people"] == 0
    assert cli.main([*args, "--apply"]) == 0 and "imported        7" in capsys.readouterr().out
    assert reg.stats()["states"]["sent"] == 7
    assert cli.main(["--json", *args, "--apply"]) == 0
    again = __import__("json").loads(capsys.readouterr().out)
    assert again["summary"] == {"unchanged": 7} and [r["row"] for r in again["rows"]] == list(range(1, 8))


def test_a_status_is_read_by_whole_words_and_never_guessed(tmp_path):
    from oneknock.importer import _NOT_SENT, _SENT, _STOP

    def kind(s):
        return "stop" if _STOP.search(s) else "sent" if s and not _NOT_SENT.search(s) and _SENT.search(s) else "left out"
    sent = ["sent", "emailed 2026-12-01", "Contacted", "replied", "done", "sent - no reply", "contacted, not replied",
            "followed up", "connected", "delivered", "resent", "no reply", "not interested", "opened"]
    left = ["not contacted", "not emailed yet", "unsent", "to be contacted", "abandoned", "undelivered", "queued", "draft",
            "pending", "not sent", "never contacted", "will be emailed", "scheduled", "Emailed (bounced)", "warm", "yes",
            "condone", "present", "sentiment: good", "nonstop"]
    stop = ["unsubscribed", "Unsubscribe", "do not contact", "opted out", "opt-out", "DNC", "sent, then unsubscribed",
            "asked us to stop", "STOP"]
    assert [s for s in sent if kind(s) != "sent"] == []
    assert [s for s in left if kind(s) != "left out"] == []       # "abandoned" contains "done": it used to count as sent
    assert [s for s in stop if kind(s) != "stop"] == []
    f = tmp_path / "s.csv"
    f.write_text("email,status\na@example.org,sent\nb@example.org,\nc@example.org,unsubscribed\nd@example.org,abandoned\n")
    rows, skipped = read_csv(str(f), "email", "alice")
    assert [(r["identifiers"]["email"], r.get("stop", False)) for r in rows] == [("a@example.org", False),
                                                                                 ("c@example.org", True)]
    assert [(s["line"], s["reason"][:9]) for s in skipped] == [(3, "no status"), (5, "status 'a")]
    f.write_text("email\nb@example.org\n")                       # no status column at all: every row is history
    assert len(read_csv(str(f), "email", "alice")[0]) == 1


def test_the_email_column_is_the_one_called_email_not_a_postal_address(tmp_path):
    f = tmp_path / "h.csv"
    f.write_text("Name,Address,Email,Company\nAsha Rao,12 Example Street,asha.rao@example.org,Example Health\n")
    rows, _ = read_csv(str(f), "email", "alice")
    assert rows[0]["identifiers"]["email"] == "asha.rao@example.org"
    f.write_text("Name,Address\nAsha Rao,asha.rao@example.org\n")          # with nothing better, "Address" is still read
    assert read_csv(str(f), "email", "alice")[0][0]["identifiers"]["email"] == "asha.rao@example.org"


def test_an_opt_out_in_the_file_becomes_do_not_contact(reg):
    reg.claim("bob", {"email": "ben.okoro@example.org"}, "email", label="Ben Okoro")
    reg.suppress("bob", raw={"email": "chen.wei@example.org"})
    rows = [{"identifiers": {"email": "asha.rao@example.org"}, "stop": True},
            {"identifiers": {"email": "ben.okoro@example.org"}, "stop": True, "owner": "alice", "channel": "email"},
            {"identifiers": {"email": "chen.wei@example.org"}, "stop": True},
            {"identifiers": {"email": "nobody"}, "stop": True}]
    preview = reg.import_rows("alice", rows)
    assert [r["outcome"] for r in preview["rows"]] == ["do_not_contact"] * 3 + ["invalid"]
    assert reg.check({"email": "asha.rao@example.org"}, viewer="bob")["verdict"] == "free"        # a preview writes nothing
    out = reg.import_rows("alice", rows, apply=True)
    assert [r.get("recorded") for r in out["rows"]] == [True, True, False, None]
    for who in ("asha.rao", "ben.okoro", "chen.wei"):
        assert reg.check({"email": f"{who}@example.org"}, viewer="bob")["verdict"] == "do_not_contact"
        assert reg.claim("bob", {"email": f"{who}@example.org"}, "email")["outcome"] == "do_not_contact"
    assert reg.stats()["states"] == {"claimed": 0, "sent": 0, "do_not_contact": 3, "free": 0, "expired": 0}
    assert all(p["label"] is None for p in reg.people())


def test_a_row_that_meets_a_stop_or_somebody_elses_contact_still_teaches_its_other_identifiers(reg):
    """A claim does; an import used to stop short, and the person was granted by the identifier it had dropped."""
    reg.suppress("alice", raw={"email": "asha.rao@example.org"})
    reg.claim("alice", {"email": "ben.okoro@example.org"}, "email")
    reg.sent("alice", raw={"email": "ben.okoro@example.org"})
    rows = [{"identifiers": {"email": "asha.rao@example.org", "linkedin": "in/asha-rao-12ab"}, "owner": "bob", "channel": "email"},
            {"identifiers": {"email": "ben.okoro@example.org", "x": "@example_ben"}, "owner": "bob", "channel": "email"}]
    assert [r["outcome"] for r in reg.import_rows("bob", rows, apply=True)["rows"]] == ["do_not_contact", "conflict"]
    assert reg.claim("carol", {"linkedin": "in/asha-rao-12ab"}, "linkedin")["outcome"] == "do_not_contact"
    assert reg.claim("carol", {"x": "@example_ben"}, "x")["outcome"] == "taken"
    assert all(k["hint"] is None for p in reg.people(state="do_not_contact") for k in p["known_by"])


def test_a_message_that_went_out_outranks_somebody_elses_unused_claim(reg):
    """The import used to call it a conflict and leave the claim: the claimer then sent a second message."""
    reg.claim("alice", {"email": "asha.rao@example.org"}, "email")
    rows = [{"identifiers": {"email": "asha.rao@example.org"}, "owner": "bob", "channel": "email", "sent_at": "2026-11-01"}]
    preview = reg.import_rows("bob", rows)
    assert preview["rows"][0]["outcome"] == "imported" and "alice held an unused claim" in preview["rows"][0]["notes"][0]
    assert reg.claim("alice", {"email": "asha.rao@example.org"}, "email")["outcome"] == "already_yours"      # a preview
    reg.import_rows("bob", rows, apply=True)
    assert reg.claim("alice", {"email": "asha.rao@example.org"}, "email")["outcome"] == "taken"
    assert reg.sent("alice", raw={"email": "asha.rao@example.org"})["outcome"] == "not_yours"
    assert reg.stats()["double_holds"] == 1 and reg.stats()["owners"]["bob"] == {"claimed": 0, "sent": 1}


def test_a_long_file_is_cut_by_size_as_well_as_by_rows(served, tmp_path, monkeypatch, capsys):
    """Five thousand rows with a profile link and a name each are over the server's 2 MiB: every part was refused."""
    from oneknock import cli
    base, reg = served
    rows = [{"identifiers": {"email": f"p{i}@example.org"}, "label": "x" * 300} for i in range(40)]
    parts = list(cli._parts(rows))
    assert [start for start, _ in parts] == [0] and sum(len(p) for _, p in parts) == 40
    monkeypatch.setattr(cli, "CHUNK_BYTES", 2000)
    parts = list(cli._parts(rows))
    assert len(parts) > 5 and [r for _, p in parts for r in p] == rows
    assert all(len(__import__("json").dumps(p)) < 2600 for _, p in parts) and list(cli._parts([])) == []
    assert [len(p) for _, p in cli._parts([{"label": "y" * 5000}] * 3)] == [1, 1, 1]       # one row over the size
    f = tmp_path / "wide.csv"
    f.write_text("email,name\n" + "".join(f"wide{i}@example.org,{'N' * 150}\n" for i in range(60)))
    monkeypatch.setenv("ONEKNOCK_URL", base)
    monkeypatch.setenv("ONEKNOCK_OPERATOR", "alice")
    monkeypatch.delenv("ONEKNOCK_TOKEN", raising=False)
    assert cli.main(["import", str(f), "--channel", "email", "--owner", "alice", "--apply", "--name-labels"]) == 0
    assert "imported        60" in capsys.readouterr().out and reg.stats()["states"]["sent"] == 60


def test_an_import_that_left_rows_out_does_not_end_as_a_success(served, tmp_path, monkeypatch, capsys):
    from oneknock import cli
    base, reg = served
    f = tmp_path / "some.csv"
    f.write_text("email\ngood@example.org\nnot an address\n")
    monkeypatch.setenv("ONEKNOCK_URL", base)
    monkeypatch.setenv("ONEKNOCK_OPERATOR", "alice")
    monkeypatch.delenv("ONEKNOCK_TOKEN", raising=False)
    args = ["import", str(f), "--channel", "email", "--owner", "alice", "--apply"]
    assert cli.main(args) == 1
    said = capsys.readouterr().out
    assert "imported        1" in said and "1 row(s) were left out and need a look" in said
    assert reg.stats()["states"]["sent"] == 1               # the good row is in; the status is about the other one
    assert cli.main(["--json", *args]) == 1


# ---- files as other tools really write them

def _parse(text, **kw):
    from oneknock.importer import parse_csv
    tally = {}
    rows, skipped = parse_csv(text.encode(), tally=tally, **kw)
    return rows, skipped, tally


def test_an_export_that_starts_with_notes_is_read_from_the_line_that_names_the_columns(reg):
    """LinkedIn's list of connections: three lines of notes, then First Name, Last Name, URL, Email Address,
    Company, Position, Connected On. None of URL, Email Address and Connected On used to be recognised, so every
    row went in by name alone and the dates were lost."""
    rows, skipped = read_csv(str(FX / "linkedin_connections.csv"), "linkedin", "alice", True)
    assert skipped == [] and [r["line"] for r in rows] == [5, 6, 8]            # as a spreadsheet numbers them
    first = rows[0]
    assert first["identifiers"] == {"email": "asha.rao@example.org", "x": "", "name": "Asha Rao", "org": "Example Health",
                                    "linkedin": "https://www.linkedin.com/in/asha-rao-example"}
    assert [r["sent_at"] for r in rows] == ["2026-12-21", "2026-11-03", "2026-10-15"]
    assert rows[2]["identifiers"]["org"] == "Example Labs, Inc." and rows[2]["label"] == "Gita Menon, Example Labs, Inc."
    for r in rows:
        r.pop("line")
    assert reg.import_rows("alice", rows, apply=True)["summary"] == {"imported": 3}
    assert reg.claim("bob", {"linkedin": "linkedin.com/in/emeka-obi-example"}, "email")["outcome"] == "taken"
    # the same with semicolons, as Excel saves it in much of Europe
    text = (FX / "linkedin_connections.csv").read_text()
    again, _, _ = _parse(text.replace('"Example Labs, Inc."', "Example Labs Inc").replace(",", ";"), default_channel="linkedin")
    assert [r["identifiers"]["linkedin"] for r in again] == [r["identifiers"]["linkedin"] for r in rows]


def test_a_file_with_no_line_naming_its_columns_says_so():
    with pytest.raises(ValueError, match="needs a line that names its columns"):
        _parse("asha.rao@example.org,Asha Rao\nemeka.obi@example.org,Emeka Obi\n")


def test_column_names_other_tools_use_and_two_columns_with_one_name():
    rows, _, _ = _parse("E-mail Address,Email ID,Company Name,LinkedIn Profile,Twitter Handle,Date Sent,Sent By\n"
                        "a@example.org,ignored@example.org,Example Co,in/a-example,@a_example,2026-12-01 10:00:00 +0530,Alice\n",
                        default_channel="email")
    assert rows[0]["identifiers"] == {"email": "a@example.org", "linkedin": "in/a-example", "x": "@a_example", "name": "",
                                      "org": "Example Co"}
    assert rows[0]["sent_at"] == "2026-12-01T10:00:00+05:30" and rows[0]["owner"] == "Alice"
    # two columns both called Email: the first that has something in it, not silently the last
    rows, _, _ = _parse("Email,Name,Email\nwork@example.org,Asha,home@example.org\n,Emeka,emeka@example.org\n",
                        default_channel="email")
    assert [r["identifiers"]["email"] for r in rows] == ["work@example.org", "emeka@example.org"]
    # "Email" beats a postal "Address" wherever it stands, and an empty Email cell never falls back to the street
    rows, _, _ = _parse("Address,Email\n12 Example Street,a@example.org\n14 Example Street,\n", default_channel="email")
    assert [r["identifiers"]["email"] for r in rows] == ["a@example.org", ""]


def test_a_url_column_is_a_profile_only_when_it_says_so():
    rows, _, _ = _parse("Name,URL\nAsha,https://www.linkedin.com/in/asha-rao-example\nEmeka,https://x.com/emeka_example\n"
                        "Gita,https://twitter.com/gita_example\nHari,https://example.org/about-us\n", default_channel="other")
    got = [(r["identifiers"]["linkedin"], r["identifiers"]["x"]) for r in rows]
    assert got == [("https://www.linkedin.com/in/asha-rao-example", ""), ("", "https://x.com/emeka_example"),
                   ("", "https://twitter.com/gita_example"), ("", "")]                   # a company's site is nobody
    rows, _, _ = _parse("Name,Profile\nEmeka,https://x.com/emeka_example\nAsha,in/asha-rao-example\n", default_channel="x")
    assert [(r["identifiers"]["linkedin"], r["identifiers"]["x"]) for r in rows] == [
        ("", "https://x.com/emeka_example"), ("in/asha-rao-example", "")]


def test_a_column_of_yes_and_no_is_read_as_that_and_never_as_everybody_contacted(reg):
    """A "Sent?" column was taken for a date column. "No" is not a date, so every row was imported as contacted
    today, the ones that said No included, and each of those people was then blocked for the whole team."""
    rows, skipped, _ = _parse("Email,Sent?\na@example.org,Yes\nb@example.org,No\nc@example.org,\nd@example.org,y\n"
                              "e@example.org,TRUE\nf@example.org,0\n", default_channel="email", default_owner="alice")
    assert [r["identifiers"]["email"] for r in rows] == ["a@example.org", "d@example.org", "e@example.org"]
    assert [s["line"] for s in skipped] == [3, 4, 7] and "says 'No'" in skipped[0]["reason"]
    assert "nothing in this row says" in skipped[1]["reason"]
    assert all(r["sent_at"] is None and "warnings" not in r for r in rows)
    # beside a status column: no wins, yes fills an empty status, and a status that says queued still wins
    rows, skipped, _ = _parse("Email,Contacted,Status\na@example.org,yes,\nb@example.org,no,Sent\nc@example.org,,Replied\n"
                              "d@example.org,yes,Queued\ne@example.org,,\nf@example.org,yes,Unsubscribed\n",
                              default_channel="email")
    assert [(r["identifiers"]["email"], r.get("stop", False)) for r in rows] == [
        ("a@example.org", False), ("c@example.org", False), ("f@example.org", True)]
    assert [s["line"] for s in skipped] == [3, 5, 6]
    # a column of real dates is still a column of dates, and a row with none in it is not known to be sent
    rows, skipped, _ = _parse("Email,Sent\na@example.org,2026-12-01\nb@example.org,\n", default_channel="email")
    assert [r["sent_at"] for r in rows] == ["2026-12-01"] and [s["line"] for s in skipped] == [3]


def test_the_words_a_status_is_read_by_and_the_count_of_how_each_was_read():
    statuses = ["Sent", "Yes", "Y", "Completed", "Accepted", "Invited", "Reply received", "Meeting booked", "Finished",
                "Got a reply", "In conversation", "No", "Not invited", "Not completed", "To be completed", "Incomplete",
                "Stage 3", "Won't contact", "N", "Opted out"]
    text = "Email,Status\n" + "".join(f"p{i}@example.org,{s}\n" for i, s in enumerate(statuses)) + "p99@example.org,sent\n"
    rows, skipped, tally = _parse(text, default_channel="email")
    read = {k: v[0] for k, v in tally.items()}
    assert [k for k, v in read.items() if v == "sent"] == statuses[:11]
    assert [k for k, v in read.items() if v == "left out"] == statuses[11:19] and read["Opted out"] == "do not contact"
    assert tally["Sent"] == ["sent", 2] and len(rows) == 13 and len(skipped) == 8          # counted whatever the case
    # the file's own word for "sent", named by the person importing it
    rows, skipped, tally = _parse(text, default_channel="email", sent_words=["stage 3", " ", "nothing like this"])
    assert tally["Stage 3"] == ["sent", 1] and len(rows) == 14 and len(skipped) == 7


def test_the_command_line_shows_how_statuses_were_read_and_takes_sent_status(served, tmp_path, monkeypatch, capsys):
    from oneknock import cli
    base, reg = served
    f = tmp_path / "stages.csv"
    f.write_text("Email,Stage\na@example.org,Replied\nb@example.org,Nurture\nc@example.org,Nurture\nd@example.org,Queued\n")
    monkeypatch.setenv("ONEKNOCK_URL", base)
    monkeypatch.setenv("ONEKNOCK_OPERATOR", "alice")
    monkeypatch.delenv("ONEKNOCK_TOKEN", raising=False)
    args = ["import", str(f), "--channel", "email", "--owner", "alice"]
    assert cli.main(args) == 0
    said = capsys.readouterr().out
    assert "status read as sent: Replied (1)" in said and "status read as left out: Nurture (2), Queued (1)" in said
    assert "--sent-status" in said and "columns read: Email (an email address), Stage (a status)" in said
    assert cli.main([*args, "--sent-status", "nurture, Other", "--apply"]) == 0
    assert "imported        3" in capsys.readouterr().out and reg.stats()["states"]["sent"] == 3


def test_a_file_that_only_reads_cleanly_with_its_own_separator_is_still_read():
    """Cut at semicolons, a quoted cell with a comma in it can run on to the end of a long file, past what a CSV
    cell may hold. That reading is dropped, not the file."""
    text = ("email,note\n" + "a@example.org,see;\"draft\n"
            + "".join(f"p{i}@example.org,{'filler ' * 20}\n" for i in range(1200)) + "b@example.org,plain\n")
    rows, skipped, _ = _parse(text, default_channel="email")
    assert len(rows) == 1202 and rows[0]["identifiers"]["email"] == "a@example.org" and skipped == []
    assert rows[-1]["identifiers"]["email"] == "b@example.org" and rows[-1]["line"] == 1203
    import csv as csvlib
    with pytest.raises(csvlib.Error):
        _parse("email\n\"" + "x" * 140000 + "\n", default_channel="email")       # one cell too long in every reading


def test_a_date_that_can_only_be_read_one_way_is_read_that_way_whatever_the_rest_of_the_file_does():
    """One row written 21/12/2026 and another 12/21/2026 used to cancel each other out: both lost their dates."""
    rows, _, _ = _parse("email,date\na@example.org,21/12/2026\nb@example.org,12/21/2026\nc@example.org,03/04/2026\n"
                        "d@example.org,46377\ne@example.org,46377.75\nf@example.org,12345\ng@example.org,31/02/2026\n",
                        default_channel="email")
    assert [r["sent_at"] for r in rows] == ["2026-12-21", "2026-12-21", None, "2026-12-21", "2026-12-21", None, None]
    assert "warnings" not in rows[0] and "warnings" not in rows[1]
    assert "two ways" in rows[2]["warnings"][0] and "day number, read as 2026-12-21" in rows[3]["warnings"][0]
    assert "two ways or not at all" in rows[5]["warnings"][0] and "two ways or not at all" in rows[6]["warnings"][0]
    # a file whose rows agree still settles the ones that could be read either way
    rows, _, _ = _parse("email,date\na@example.org,21/12/2026\nb@example.org,03/04/2026\n", default_channel="email")
    assert [r["sent_at"] for r in rows] == ["2026-12-21", "2026-04-03"]
    # a number in a column of yes and no is not a day number
    rows, skipped, _ = _parse("email,sent\na@example.org,1\nb@example.org,0\n", default_channel="email")
    assert len(rows) == 1 and rows[0]["sent_at"] is None and len(skipped) == 1


def test_a_workbook_or_another_file_picked_by_mistake_is_named_for_what_it_is(tmp_path):
    """Read as text, a database file gave sixty rows that looked like people."""
    import sqlite3
    import zipfile
    book = tmp_path / "list.xlsx"
    with zipfile.ZipFile(book, "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", "<row><c>email</c></row><row><c>a@example.org</c></row>")
    db = tmp_path / "list.db"
    c = sqlite3.connect(db)
    c.execute("CREATE TABLE people(email TEXT, name TEXT)")
    c.executemany("INSERT INTO people VALUES (?, ?)", [(f"p{i}@example.org", "email,name") for i in range(50)])
    c.commit(), c.close()
    noise = tmp_path / "noise.bin"
    noise.write_bytes(b"email,name\n" + bytes(range(1, 32)) * 40)
    for path, words in ((book, "workbook"), (db, "database file"), (noise, "isn't text")):
        with pytest.raises(ValueError, match=words) as e:
            read_csv(str(path), "email", "alice")
        assert "then CSV" in str(e.value)
    with pytest.raises(ValueError, match="a PDF"):
        _parse("%PDF-1.7 email,name")


# ---- a second independent review: what a tracker or a CRM export really looks like

def test_each_cell_about_sending_is_read_for_itself(reg):
    """One "N/A" among the yes and no of a Contacted column made the whole column a column of dates. "No" is not a
    date, so every row went in as contacted today, and the "No" people were taken for the whole team."""
    rows, skipped, tally = _parse("Name,Email,Company,Contacted\nAsha,a@example.org,Example,Yes\nBen,b@example.org,Example,No\n"
                                  "Chen,c@example.org,Example,N/A\nDana,d@example.org,Example,\u274c\n"
                                  "Emeka,e@example.org,Example,not yet\nFay,f@example.org,Example,no (bounced)\n"
                                  "Gita,g@example.org,Example,2026-12-01\nHari,h@example.org,Example,3\n"
                                  "Ines,i@example.org,Example,\u2705\n", default_channel="email", default_owner="alice")
    assert [(r["identifiers"]["email"], r["sent_at"]) for r in rows] == [
        ("a@example.org", None), ("g@example.org", "2026-12-01"), ("i@example.org", None)]
    assert [s["line"] for s in skipped] == [3, 4, 5, 6, 7, 9] and "'3' doesn't say" in skipped[-1]["reason"]
    assert tally["Contacted: No"] == ["left out", 1] and tally["Contacted: Yes"] == ["sent", 1]
    for r in rows:
        r.pop("line")
    reg.import_rows("alice", rows, apply=True)
    assert reg.claim("bob", {"email": "b@example.org"}, "email")["outcome"] == "granted"        # Ben was never written to
    # a yes/no column beside a date column: both are read, and "no" wins
    rows, skipped, _ = _parse("Email,Sent?,Date sent\na@example.org,yes,2026-12-01\nb@example.org,no,\n"
                              "c@example.org,no,2026-12-03\nd@example.org,,2026-12-04\ne@example.org,,\n",
                              default_channel="email")
    assert [(r["identifiers"]["email"], r["sent_at"]) for r in rows] == [("a@example.org", "2026-12-01"),
                                                                         ("d@example.org", "2026-12-04")]
    assert [s["line"] for s in skipped] == [3, 4, 6]


def test_a_file_that_says_who_was_sent_to_only_by_its_dates_or_ticks_is_not_all_contacted():
    """With no column called status every row counted as contacted: the people with no date sent, the FALSE under
    "Emailed", the "Open - Not Contacted" of a CRM. The preview gave no hint, and an import can't be undone."""
    rows, skipped, _ = _parse("Email,Date sent\na@example.org,2026-12-01\nb@example.org,\nc@example.org,21 Dec 2026\n",
                              default_channel="email")
    assert [r["identifiers"]["email"] for r in rows] == ["a@example.org", "c@example.org"] and skipped[0]["line"] == 3
    for header in ("Emailed", "Email Sent", "Messaged?", "Reached out"):
        rows, skipped, _ = _parse(f"Email,{header}\na@example.org,TRUE\nb@example.org,FALSE\nc@example.org,\n",
                                  default_channel="email")
        assert [r["identifiers"]["email"] for r in rows] == ["a@example.org"] and len(skipped) == 2, header
    rows, skipped, tally = _parse("Email,Lead Status\na@example.org,Open - Not Contacted\nb@example.org,New\n"
                                  "c@example.org,Working - Contacted\nd@example.org,Unqualified\n", default_channel="email")
    assert [r["identifiers"]["email"] for r in rows] == ["c@example.org"] and len(skipped) == 3
    assert tally["Working - Contacted"] == ["sent", 1] and tally["New"] == ["left out", 1]
    # a plain list with a date on some rows only: the rows without one are left out; with none at all, every row counts
    rows, skipped, _ = _parse("Email,Date\na@example.org,2026-12-01\nb@example.org,\n", default_channel="email")
    assert len(rows) == 1 and "no date in this row" in skipped[0]["reason"]
    rows, skipped, _ = _parse("Email,Date\na@example.org,\nb@example.org,\n", default_channel="email")
    assert len(rows) == 2 and skipped == []


def test_a_column_of_addresses_or_profiles_is_read_whatever_it_is_called(reg):
    """Person Linkedin Url, Emails, Business Email, E-Mail-Adresse and X (Twitter) were not read. The row went in by
    its name or its one address, and a teammate claiming by the profile or the other address was granted."""
    text = ("First Name,Last Name,Company Name for Emails,Emails,Person Linkedin Url,X (Twitter),Phone\n"
            "Asha,Rao,Example Health,asha.rao@example.org; asha@personal.example.org,http://www.linkedin.com/in/asha-rao-example,@asha_builds,555\n"
            "Emeka,Obi,Example Bio,emeka.obi@example.org,,https://x.com/emeka_example,\n")
    report = {}
    from oneknock.importer import parse_csv
    rows, skipped = parse_csv(text.encode(), "email", "alice", report=report)
    assert rows[0]["identifiers"] == {"email": "asha.rao@example.org", "linkedin": "http://www.linkedin.com/in/asha-rao-example",
                                      "x": "@asha_builds", "name": "Asha Rao", "org": "Example Health"}
    assert rows[0]["also"] == ["asha@personal.example.org"] and rows[1]["identifiers"]["x"] == "https://x.com/emeka_example"
    read = {c["name"]: c["read"] for c in report["columns"]}
    assert read["Emails"] == "an email address" and read["Person Linkedin Url"] == "a LinkedIn profile"
    assert read["X (Twitter)"] == "an X handle" and read["Phone"] is None and report["weak_only"] == 0
    for r in rows:
        r.pop("line")
    assert reg.import_rows("alice", rows, apply=True)["summary"] == {"imported": 2}
    for ids in ({"linkedin": "in/asha-rao-example"}, {"email": "asha@personal.example.org"}, {"x": "asha_builds"}):
        assert reg.claim("bob", ids, "email")["outcome"] == "taken", ids
    for header in ("Business Email", "E-Mail-Adresse", "Correo", "Kontakt"):       # by name, or by what is in it
        rows, _, _ = _parse(f"Name,{header}\nAsha,asha.rao@example.org\nEmeka,emeka.obi@example.org\n", default_channel="email")
        assert [r["identifiers"]["email"] for r in rows] == ["asha.rao@example.org", "emeka.obi@example.org"], header
    # rows with a name and nothing else can't be matched on: the report counts them
    report = {}
    parse_csv(b"Name,Company\nAsha Rao,Example\n", "email", "alice", report=report)
    assert report["weak_only"] == 1


def test_a_word_in_a_profile_column_is_never_somebodys_profile(reg):
    """"connected", "sent", "dm" or "n" under LinkedIn or X was taken as a profile, and every row sharing the word
    became one record. One of them saying stop then stopped the others."""
    text = ("Email,LinkedIn,X\na@example.org,connected,dm\nb@example.org,connected,sent\nc@example.org,sent,n\n"
            "d@example.org,,\n")
    rows, skipped, _ = _parse(text, default_channel="email", default_owner="alice")
    assert [(r["identifiers"]["email"], r["identifiers"]["linkedin"], r["identifiers"]["x"]) for r in rows] == [
        ("a@example.org", "", ""), ("b@example.org", "", ""), ("c@example.org", "", "")]
    assert [s["line"] for s in skipped] == [5]              # the columns are about sending, and that row says nothing
    for r in rows:
        r.pop("line")
    assert reg.import_rows("alice", rows, apply=True)["summary"] == {"imported": 3} and reg.stats()["people"] == 3
    # among real profiles, a word is left out of the row and said so
    rows, _, _ = _parse("Email,LinkedIn\na@example.org,https://www.linkedin.com/in/a-example\nb@example.org,pending\n",
                        default_channel="email")
    assert rows[1]["identifiers"]["linkedin"] == "" and "is not a profile" in rows[1]["warnings"][0]
    # handles written without the @ are handles where the column plainly lists handles
    rows, _, _ = _parse("Email,Twitter\na@example.org,asha_builds\nb@example.org,emeka_ex\n", default_channel="x")
    assert [r["identifiers"]["x"] for r in rows] == ["asha_builds", "emeka_ex"]
    # an organisation's handle on its people's rows is nobody's
    rows, _, _ = _parse("Email,X\na@example.org,@examplehealth\nb@example.org,@examplehealth\nc@example.org,@chen_w\n",
                        default_channel="email")
    assert [r["identifiers"]["x"] for r in rows] == ["", "", "@chen_w"] and "organisation" in rows[0]["warnings"][0]


def test_a_quote_that_never_closes_is_an_error_and_a_title_line_is_not_the_header():
    """One cell starting with a quotation mark and never ending took the rest of a thousand-row file into itself:
    three people were imported, nothing was reported, and the others read as free."""
    text = "email,note\na@example.org,fine\nb@example.org,\"said hi\n" + "".join(
        f"p{i}@example.org,ok\n" for i in range(50))
    with pytest.raises(ValueError, match="line 3: a quotation mark is opened and never closed"):
        _parse(text, default_channel="email")
    rows, _, _ = _parse('email,note\na@example.org,"two\nlines"\nb@example.org,ok\n', default_channel="email")
    assert len(rows) == 2                                    # a note with a line break in it is fine
    # the header is the line that names the most columns, not the first with a familiar word in it
    rows, skipped, _ = _parse("To,all founders\nEmail,Name,Status\na@example.org,Asha,sent\nb@example.org,Ben,not sent\n",
                              default_channel="email")
    assert [r["identifiers"]["email"] for r in rows] == ["a@example.org"] and [s["line"] for s in skipped] == [4]
    rows, _, _ = _parse("LinkedIn\nFirst Name,Last Name,Email\nAsha,Rao,a@example.org\nAsha,Menon,m@example.org\n",
                        default_channel="linkedin")
    assert [(r["identifiers"]["name"], r["identifiers"]["linkedin"]) for r in rows] == [("Asha Rao", ""), ("Asha Menon", "")]


def test_smaller_things_other_tools_write():
    # whether an address was verified is not whether a message went out
    rows, skipped, _ = _parse("Email,Email Status\na@example.org,Verified\nb@example.org,Unavailable\n", default_channel="email")
    assert len(rows) == 2 and skipped == []
    # a postal address, a company page and a sales link are nobody's identifier, and no reason to refuse the row
    rows, _, _ = _parse("Name,Company,Address,URL\nAsha Rao,Example,12 Example Street,https://www.linkedin.com/company/example\n"
                        "Ben Okoro,Example,14 Example Street,https://www.linkedin.com/sales/lead/ABC\n", default_channel="other")
    assert [r["identifiers"] for r in rows] == [
        {"email": "", "linkedin": "", "x": "", "name": "Asha Rao", "org": "Example"},
        {"email": "", "linkedin": "", "x": "", "name": "Ben Okoro", "org": "Example"}]
    # channels as people write them
    rows, _, _ = _parse("Email,Channel\na@example.org,Twitter\nb@example.org,LinkedIn DM\nc@example.org,E-mail\n"
                        "d@example.org,Phone\ne@example.org,X\nf@example.org,\n", default_channel="email")
    assert [r["channel"] for r in rows] == ["x", "linkedin", "email", "other", "x", "email"]
    # a time with PM, and statuses that end in their answer
    rows, skipped, tally = _parse("Email,Status,Sent at\na@example.org,Sent: no,\nb@example.org,Sent: yes,2026-12-21 10:30 PM\n"
                                  "c@example.org,Do not email,\nd@example.org,Unsub,\ne@example.org,emailsUnsubscribed,\n"
                                  "f@example.org,Do not contact until January,\n", default_channel="email")
    assert [(r["identifiers"]["email"], r.get("stop", False), r["sent_at"]) for r in rows] == [
        ("b@example.org", False, "2026-12-21T22:30:00"), ("c@example.org", True, None), ("d@example.org", True, None),
        ("e@example.org", True, None), ("f@example.org", True, None)]
    assert [s["line"] for s in skipped] == [2]
    # many different statuses are counted without comparing each with every other
    import time
    text = "Email,Status\n" + "".join(f"p{i}@example.org,state number {i}\n" for i in range(20000))
    began = time.perf_counter()
    rows, skipped, tally = _parse(text, default_channel="email")
    assert len(tally) == 20000 and len(skipped) == 20000 and time.perf_counter() - began < 5


def test_a_no_for_one_channel_does_not_undo_a_yes_for_another():
    rows, skipped, _ = _parse("Email,Email Sent,LinkedIn Sent\na@example.org,FALSE,TRUE\nb@example.org,TRUE,FALSE\n"
                              "c@example.org,FALSE,FALSE\nd@example.org,,2026-12-01\n", default_channel="other")
    assert [(r["identifiers"]["email"], r["channel"], r["sent_at"]) for r in rows] == [
        ("a@example.org", "linkedin", None), ("b@example.org", "email", None), ("d@example.org", "linkedin", "2026-12-01")]
    assert [s["line"] for s in skipped] == [4]
    # but a no that is about the message as such does
    rows, skipped, _ = _parse("Email,Sent?,LinkedIn Sent\na@example.org,no,TRUE\n", default_channel="other")
    assert rows == [] and "'Sent?' column says 'no'" in skipped[0]["reason"]


def test_an_opt_out_row_does_everything_stop_does(reg):
    """A row that said "unsubscribed" kept less than the Said stop button: hints stayed on somebody already on do not
    contact, a name-only row made a new record each time, and the look-alike keys were not kept, so the +tag address
    and the name of somebody who said stop were granted without a question."""
    stop = lambda ids: {"identifiers": ids, "owner": "alice", "channel": "email", "stop": True}       # noqa: E731
    who = {"email": "asha.rao@example.org", "name": "Asha Rao", "org": "Example Health"}
    out = reg.import_rows("alice", [stop(who), stop({"name": "Dana Silva", "org": "Mock Bio"}),
                                    stop({"email": "not an address", "x": "@ben_ok"})], apply=True)
    assert out["summary"] == {"do_not_contact": 3} and "not usable and left out: email" in out["rows"][2]["notes"][0]
    assert reg.claim("bob", {"email": "asha.rao+news@example.org"}, "email")["outcome"] == "possible_match"
    assert reg.claim("bob", {"name": "Asha Rao", "org": "Example Health", "x": "@asha_new"}, "x")["outcome"] == "possible_match"
    before = reg.stats()["people"]
    again = reg.import_rows("alice", [stop({**who, "linkedin": "in/asha-rao-example"}),
                                      stop({"name": "Dana Silva", "org": "Mock Bio"})], apply=True)
    assert again["summary"] == {"do_not_contact": 2} and reg.stats()["people"] == before         # nobody added twice
    rows = list(reg.export())
    assert all(cell in ("email", "x", "linkedin", "name", "email | name", "email | linkedin | name") or "•" not in cell
               for row in rows[1:] if row[3] == "do_not_contact" for cell in [row[2]]), rows
    assert not any("•" in row[2] for row in rows[1:] if row[3] == "do_not_contact")           # no hint of them, still
    # a record number too long to be one is that row's mistake, not the whole file's
    out = reg.import_rows("alice", [{"identifiers": {"email": "x@example.org"}, "owner": "alice", "channel": "email",
                                     "same_as": "9" * 23}, {"identifiers": {"email": "y@example.org"}, "owner": "alice",
                                                            "channel": "email"}], apply=True)
    assert out["summary"] == {"invalid": 1, "imported": 1}


@pytest.mark.parametrize("text", [
    "i\u00a6\u0161" * 5_300,                                                          # 16 KB that isn't a CSV, and no @ in it
    "Email,Notes\na@example.org," + "k" * 16_000 + "\n",                              # one long word in a cell
    "Email,Status\na@example.org,\"-no" + " " * 60_000 + "x\"\n",
    ",".join(["email"] * 1_900) + "\n" + "a@example.org\n" * 20_000,
    "Email,Email 2,Email 3\n" + ",".join('"' + " ".join(f"{k}{i}@example.org" for i in range(6_000)) + '"' for k in "pqr"),
], ids=["nonsense", "long-word", "spaces", "columns", "addresses"])
def test_no_file_can_hold_the_server_up(text):
    """50 KB with no @ in it took over a minute to refuse, and while one pattern is being matched nobody else is
    served. What reading a file costs must grow with its size and no faster."""
    import contextlib
    import time
    began = time.perf_counter()
    with contextlib.suppress(ValueError):
        parse_csv(text.encode(), "email", tally={}, report={})
    assert time.perf_counter() - began < 5


def test_a_file_with_very_many_columns_says_so_and_only_so_many_of_a_kind_are_read():
    with pytest.raises(ValueError, match="2001 columns"):
        parse_csv(("email," + ",".join(f"c{i}" for i in range(2_000)) + "\na@example.org\n").encode(), "email")
    names = [f"Email {i}" for i in range(1, 26)]
    report: dict = {}
    rows, _ = parse_csv((",".join(names) + "\n" + ",".join(f"p{i}@example.org" for i in range(1, 26)) + "\n").encode(),
                        "email", report=report)
    assert rows[0]["identifiers"]["email"] == "p1@example.org" and len(rows[0]["also"]) == 5
    assert [c["read"] for c in report["columns"]] == ["an email address"] * 20 + [None] * 5       # and it says so
