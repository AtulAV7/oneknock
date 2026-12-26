"""Read a CSV of past outreach into rows the registry can import.

Columns are matched by name, case and punctuation ignored. Any of these work:

  email      email, e-mail, to, address
  linkedin   linkedin, linkedin_url, profile, profile_url
  x          x, twitter, handle, x_handle
  name       name, full_name (or first_name + last_name)
  org        org, organisation, organization, company
  channel    channel                    (or pass a default for the whole file)
  owner      owner, operator, sender    (or pass a default for the whole file)
  status     status                     rows are imported only if this says they were contacted
  sent_at    sent_at, sent, date, at    ISO date or date-time; a date inside the status ("emailed 2026-12-21") works
  label      label                      optional text shown on the dashboard
  same_as    same_as                    a record number, to settle a row the preview sent to review
  distinct   distinct                   yes, to say a look-alike is a different person

A row with no status column counts as contacted. A row whose status says queued, pending, draft or similar is
skipped: history is what was sent, not what was planned.

Files are read the way spreadsheets write them: UTF-8 with or without a mark, UTF-16 ("Unicode text"), or the Windows
code page; separated by commas, semicolons or tabs. A date that isn't ISO is read when it can only mean one day
("21 Dec 2026", "21/12/2026"); one that could mean two ("03/04/2026" in a file with nothing to tell which comes first)
is left out and reported, and the row is recorded with today's date.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime

from .identity import CHANNELS

_COLUMNS = {
    "email": ("email", "e-mail", "to", "address"),
    "linkedin": ("linkedin", "linkedinurl", "profile", "profileurl"),
    "x": ("x", "twitter", "handle", "xhandle"),
    "name": ("name", "fullname"),
    "first": ("firstname",),
    "last": ("lastname",),
    "org": ("org", "organisation", "organization", "company"),
    "channel": ("channel",),
    "owner": ("owner", "operator", "sender"),
    "status": ("status",),
    "sent_at": ("sentat", "sent", "date", "at"),
    "label": ("label",),
    "same_as": ("sameas",),
    "distinct": ("distinct",),
}
_SENT = re.compile(r"sent|emailed|contacted|requested|connected|posted|replied|messaged|done|delivered", re.I)
_NOT_SENT = re.compile(r"queued|pending|draft|planned|todo|to do|not sent|skipped|rejected|failed|bounced", re.I)
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?")


def _key(header: str) -> str:
    return re.sub(r"[^a-z]", "", header.lower()) or header.lower()


_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_NUMERIC = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")
_YMD = re.compile(r"\b(\d{4})/(\d{1,2})/(\d{1,2})\b")
_DMY_NAME = re.compile(r"\b(\d{1,2})[ -]([A-Za-z]{3,9})\.?,?[ -](\d{4})\b")
_MDY_NAME = re.compile(r"\b([A-Za-z]{3,9})\.? (\d{1,2}),? (\d{4})\b")


def decode(data: bytes) -> str:
    """The text of a CSV file as a spreadsheet saved it. UTF-8 is tried before the Windows code page because text
    in that code page is almost never valid UTF-8, while the reverse would turn every accent into two wrong letters."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    if b"\x00" in data[:400]:                      # UTF-16 without its mark
        return data.decode("utf-16-le" if data[1:2] == b"\x00" else "utf-16-be", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _delimiter(text: str) -> str:
    """Whichever of comma, semicolon and tab the header row uses most. Excel writes semicolons in much of Europe."""
    header = text.lstrip("\r\n").split("\n", 1)[0]
    counts = [(header.count(d), d) for d in (",", ";", "\t")]
    return max(counts)[1] if max(counts)[0] else ","


def _iso(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat() if 1970 <= y <= 2100 else None
    except ValueError:                              # 31 February
        return None


def _day_first(samples: list[str]) -> bool | None:
    """In 21/12/2026 the day is first; in 12/21/2026 the month is. True, False, or None when no row in the file
    settles it (every date is like 03/04/2026) or the rows disagree."""
    first = any(int(m.group(1)) > 12 for s in samples for m in [_NUMERIC.search(s)] if m)
    second = any(int(m.group(2)) > 12 for s in samples for m in [_NUMERIC.search(s)] if m)
    return None if first == second else first


def _date(text: str, day_first: bool | None) -> tuple[str | None, bool]:
    """(an ISO date or date-time, whether one was understood). Empty text is understood as "no date given"."""
    if not text.strip():
        return None, True
    m = _DATE.search(text)
    if m:
        got = m.group(0).replace(" ", "T").replace("Z", "+00:00")
        try:
            datetime.fromisoformat(got)
        except ValueError:                          # 2026-02-31
            return None, False
        return got, True
    m = _YMD.search(text)
    if m:
        got = _iso(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        return got, got is not None
    m = _DMY_NAME.search(text)
    if m and m.group(2)[:3].lower() in _MONTHS:
        got = _iso(int(m.group(3)), _MONTHS[m.group(2)[:3].lower()], int(m.group(1)))
        return got, got is not None
    m = _MDY_NAME.search(text)
    if m and m.group(1)[:3].lower() in _MONTHS:
        got = _iso(int(m.group(3)), _MONTHS[m.group(1)[:3].lower()], int(m.group(2)))
        return got, got is not None
    m = _NUMERIC.search(text)
    if m and day_first is not None:
        d, mo = (int(m.group(1)), int(m.group(2))) if day_first else (int(m.group(2)), int(m.group(1)))
        got = _iso(int(m.group(3)), mo, d)
        return got, got is not None
    return None, not re.search(r"\d", text)        # words with no number in them never were a date


def read_csv(path: str, default_channel: str | None = None, default_owner: str | None = None,
             name_labels: bool = False) -> tuple[list[dict], list[dict]]:
    """(rows to import, rows left out with the reason). Row numbers count from 2, as a spreadsheet shows them."""
    with open(path, "rb") as f:
        return parse_csv(f.read(), default_channel, default_owner, name_labels)


def parse_csv(data: bytes, default_channel: str | None = None, default_owner: str | None = None,
              name_labels: bool = False) -> tuple[list[dict], list[dict]]:
    """The same for a file's bytes, so the dashboard and the command line read a file exactly alike. A row may carry
    "warnings": things about it a person should know that didn't stop it (a date that couldn't be read).

    The registry shows a person by their label, and keeps no name otherwise. `name_labels` makes "Name, Company" the
    label of a row that has none, for somebody who would rather recognise the list than keep names out of it."""
    if default_channel and default_channel not in CHANNELS:
        raise ValueError(f"channel must be one of {', '.join(CHANNELS)}")
    text = decode(data)
    if not text.strip():
        raise ValueError("the file is empty")
    rows, skipped = [], []
    reader = csv.DictReader(io.StringIO(text, newline=""), delimiter=_delimiter(text))
    found = {}
    for h in reader.fieldnames or []:
        for field, names in _COLUMNS.items():
            if h and _key(h) in [_key(n) for n in names] and field not in found:
                found[field] = h
    if not any(k in found for k in ("email", "linkedin", "x", "name", "first")):
        raise ValueError("no column this importer recognises as an identifier (email, linkedin, x, name)")
    lines = list(enumerate(reader, 2))

    def get(r, field):
        return (r.get(found[field]) or "").strip() if field in found else ""

    day_first = _day_first([get(r, "sent_at") or get(r, "status") for _, r in lines])
    for line, r in lines:
        if not any((v or "").strip() for v in r.values() if isinstance(v, str)):
            continue                                 # a blank line in the middle of the file
        status = get(r, "status")
        if status and (_NOT_SENT.search(status) or not _SENT.search(status)):
            skipped.append({"line": line, "reason": f"status {status[:30]!r} is not a sent message"})
            continue
        when, understood = _date(get(r, "sent_at"), day_first)
        if not when and understood:
            when, understood = _date(status, day_first)
            understood = understood or not get(r, "sent_at")
        name = get(r, "name") or " ".join(x for x in (get(r, "first"), get(r, "last")) if x)
        row = {
            "line": line,
            "identifiers": {"email": get(r, "email"), "linkedin": get(r, "linkedin"), "x": get(r, "x"),
                            "name": name, "org": get(r, "org")},
            "channel": (get(r, "channel") or default_channel or "").lower(),
            "owner": get(r, "owner") or default_owner or "",
            "sent_at": when,
            "label": get(r, "label") or (", ".join(x for x in (name, get(r, "org")) if x) if name_labels else "") or None,
            "same_as": get(r, "same_as") or None,
            "distinct": get(r, "distinct") or None,
        }
        if not understood:
            row["warnings"] = [f"the date {(get(r, 'sent_at') or status)[:30]!r} could be read two ways or not at all; "
                               "today's date is recorded instead"]
        rows.append(row)
    return rows, skipped
