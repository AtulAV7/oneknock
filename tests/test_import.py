"""History import: preview first, idempotent, never merges. The CSVs in fixtures/ are invented."""
from pathlib import Path

import pytest

from oneknock.importer import read_csv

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
