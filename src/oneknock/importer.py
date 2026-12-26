"""Read a CSV of past outreach into rows the registry can import.

Columns are matched by name, case and punctuation ignored. Any of these work (the first one a file has is used):

  email      email, e-mail address, email id, work email, mail, to, recipient, address
  linkedin   linkedin, linkedin url, linkedin profile, profile, profile url
  x          x, twitter, x handle, twitter handle, x url, handle
  (either)   url, link: a LinkedIn or X profile link is recognised by what it says; any other link is ignored
  name       name, full name, contact name (or first name + last name)
  org        org, organisation, organization, company, company name, employer, account name
  channel    channel                    (or pass a default for the whole file)
  owner      owner, operator, sender, sent by    (or pass a default for the whole file)
  status     status, stage              rows are imported only if this says they were contacted
  sent_at    sent at, date sent, sent, contacted, connected on, date, at
                                        a date or date-time; a date inside the status ("emailed 2026-12-21") works.
                                        A column of yes and no ("Sent?") is read as that: only the yes rows count
  label      label                      optional text shown on the dashboard
  same_as    same_as                    a record number, to settle a row the preview sent to review
  distinct   distinct                   yes, to say a look-alike is a different person

The line that names the columns need not be the first: an export that starts with a few lines of notes (LinkedIn's
list of connections does) is read from the line that has them.

In a file with no status column every row counts as contacted. With one, each row's status decides:
  - "sent", "emailed", "contacted", "replied", "invited", "accepted", "completed", "yes" and the like: contacted;
  - "unsubscribed", "opted out", "do not contact", "stop": recorded as do not contact, so the opt-out isn't lost;
  - "queued", "draft", "not sent", "unsent", "to be contacted", "bounced", "no", an empty cell, or anything else:
    left out and reported, because history is what was sent, not what was planned, and a person wrongly marked as
    contacted is blocked for the whole team. The preview counts the rows under each status and how it was read;
    `sent_words` names further statuses of a file that mean a message went out.

Files are read the way spreadsheets write them: UTF-8 with or without a mark, UTF-16 ("Unicode text"), or the Windows
code page; separated by commas, semicolons or tabs. A date that isn't ISO is read when it can only mean one day
("21 Dec 2026", "21/12/2026"); one that could mean two ("03/04/2026" in a file with nothing to tell which comes first)
is left out and reported, and the row is recorded with today's date.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, timedelta

from .identity import CHANNELS

_COLUMNS = {        # a header's letters, lower case (see _key); the first name a file has is the one used
    "email": ("email", "emailaddress", "emailid", "workemail", "primaryemail", "contactemail", "mail", "to",
              "recipient", "address"),
    "linkedin": ("linkedin", "linkedinurl", "linkedinprofile", "linkedinprofileurl", "linkedinlink", "profile",
                 "profileurl"),
    "x": ("x", "twitter", "xhandle", "twitterhandle", "xurl", "twitterurl", "xusername", "twitterusername", "handle"),
    "link": ("url", "link", "profilelink", "socialurl"),
    "name": ("name", "fullname", "contactname"),
    "first": ("firstname", "first", "givenname"),
    "last": ("lastname", "last", "surname", "familyname"),
    "org": ("org", "organisation", "organization", "company", "companyname", "organisationname", "organizationname",
            "employer", "accountname"),
    "channel": ("channel",),
    "owner": ("owner", "operator", "sender", "sentby", "contactedby"),
    "status": ("status", "stage", "outreachstatus", "emailstatus", "contactstatus", "sequencestatus"),
    "sent_at": ("sentat", "datesent", "sentdate", "senton", "sent", "contactedat", "contactedon", "datecontacted",
                "contacted", "lastcontacted", "connectedon", "date", "at"),
    "label": ("label",),
    "same_as": ("sameas",),
    "distinct": ("distinct",),
}
_IDENTIFIERS = ("email", "linkedin", "x", "link", "name", "first")
_YES = {"yes", "y", "true", "1", "x", "\u2713", "\u2714"}
_NO = {"no", "n", "false", "0", "-", "\u2013", "\u2014"}
_VERB = (r"(?:sent|emailed|e-mailed|mailed|contacted|messaged|reached|delivered|done|posted|requested|connected|called|"
         r"invited|completed?|finished)")
_STOP = re.compile(r"\b(?:unsubscribed?|opt(?:ed)?[ -]?out|do[ -]not[ -]contact|don'?t contact|dnc|"
                   r"asked (?:us )?to stop|said stop|stop)\b", re.I)
_NOT_SENT = re.compile(r"\b(?:queued?|pending|drafts?|planned|scheduled|todo|to[ -]do|skipped|rejected|failed|bounced|"
                       r"abandoned|cancell?ed|unsent|undelivered|uncontacted|unmessaged|"
                       r"(?:not|never|no|to be|will be|yet to be|wasn't|isn't|hasn't been|haven't)(?: yet)?(?: been)? "
                       + _VERB + r")\b", re.I)
_SENT = re.compile(r"\b(?:" + _VERB[3:-1] + r"|resent|re-sent|replied|responded|answered|followed up|reached out|booked|"
                   r"opened|clicked|interested|accepted|in conversation|(?:reply|response|answer) received|"
                   r"(?:received|got) (?:a |an )?(?:reply|response|answer)|no (?:reply|response|answer)|"
                   r"awaiting (?:reply|response))\b", re.I)
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?: ?(?:Z|[+-]\d{2}:?\d{2}))?)?")
_ZONE = re.compile(r" ?([+-]\d{2}):?(\d{2})$")
_SERIAL = re.compile(r"\d{5}(?:\.\d+)?")        # a date as a spreadsheet counts it: days since the end of 1899
_X_LINK = re.compile(r"(?:^|[/.@])(?:x|twitter)\.com/", re.I)


def _key(header: str) -> str:
    return re.sub(r"[^a-z]", "", header.lower()) or header.lower()


_MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_NUMERIC = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b")
_YMD = re.compile(r"\b(\d{4})/(\d{1,2})/(\d{1,2})\b")
_DMY_NAME = re.compile(r"\b(\d{1,2})[ -]([A-Za-z]{3,9})\.?,?[ -](\d{4})\b")
_MDY_NAME = re.compile(r"\b([A-Za-z]{3,9})\.? (\d{1,2}),? (\d{4})\b")


_NOT_CSV = ((b"PK\x03\x04", "a spreadsheet workbook (or a zip file)"), (b"\xd0\xcf\x11\xe0", "an older Excel workbook"),
            (b"SQLite format 3", "a database file"), (b"%PDF", "a PDF"))
_SAVE_AS = "In the spreadsheet choose Download or Save as, then CSV, and pick that file"


def decode(data: bytes) -> str:
    """The text of a CSV file as a spreadsheet saved it. UTF-8 is tried before the Windows code page because text
    in that code page is almost never valid UTF-8, while the reverse would turn every accent into two wrong letters.

    A workbook picked by mistake is said to be one. Read as text, its bytes can hold a line that looks like a
    header and rows that look like people."""
    for starts, what in _NOT_CSV:
        if data.startswith(starts):
            raise ValueError(f"this is {what}, not a CSV. {_SAVE_AS}")
    text = _decode(data)
    sample = text[:4000]
    if sum(ch < " " and ch not in "\t\r\n" for ch in sample) > len(sample) // 50:
        raise ValueError(f"this file isn't text, so it can't be a CSV. {_SAVE_AS}")
    return text


def _decode(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return data.decode("utf-16", errors="replace")
    if b"\x00" in data[:400]:                      # UTF-16 without its mark
        return data.decode("utf-16-le" if data[1:2] == b"\x00" else "utf-16-be", errors="replace")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def _columns(cells: list[str]) -> dict[str, list[int]]:
    """Which columns of a header row hold which field. Of a field's names the first one the row has is used, and
    every column called that: a file with two "Email" columns gives the first that isn't empty."""
    keys = [_key(h) if isinstance(h, str) and h.strip() else "" for h in cells]
    found = {}
    for field, names in _COLUMNS.items():
        for want in names:
            hits = [i for i, k in enumerate(keys) if k == want]
            if hits:
                found[field] = hits
                break
    return found


def _table(text: str) -> tuple[list[list[str]], int, dict[str, list[int]]]:
    """(every line as cells, which line names the columns, the columns). Commas, semicolons and tabs are each
    tried (Excel writes semicolons in much of Europe), and the line is looked for among the first twenty, because an
    export may start with notes. Whichever reading names the most columns we know is the file's."""
    best, broken = None, None
    for delimiter in (",", ";", "\t"):
        try:
            rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
        except csv.Error as e:          # cut at the wrong character, a quote can swallow the file into one cell
            broken = e
            continue
        for i, cells in enumerate(rows[:20]):
            found = _columns(cells)
            if any(k in found for k in _IDENTIFIERS):
                if best is None or len(found) > len(best[2]):
                    best = (rows, i, found)
                break
    if best is None and broken:
        raise broken
    if best is None:
        raise ValueError("no column this importer recognises as an identifier (email, linkedin, x, name). The file "
                         "needs a line that names its columns, for example: email,name,company,status")
    return best


def _iso(y: int, m: int, d: int) -> str | None:
    try:
        return date(y, m, d).isoformat() if 1970 <= y <= 2100 else None
    except ValueError:                              # 31 February
        return None


def _day_first(samples: list[str]) -> bool | None:
    """In 21/12/2026 the day is first; in 12/21/2026 the month is. True, False, or None when no row in the file
    settles it (every date is like 03/04/2026) or the rows disagree. It is the answer for a date that could be read
    either way; one that can only be read one way is read that way."""
    first = any(int(m.group(1)) > 12 for s in samples for m in [_NUMERIC.search(s)] if m)
    second = any(int(m.group(2)) > 12 for s in samples for m in [_NUMERIC.search(s)] if m)
    return None if first == second else first


def _date(text: str, day_first: bool | None) -> tuple[str | None, bool]:
    """(an ISO date or date-time, whether one was understood). Empty text is understood as "no date given"."""
    if not text.strip():
        return None, True
    m = _DATE.search(text)
    if m:
        got = _ZONE.sub(r"\1:\2", m.group(0).replace("Z", "+00:00")).replace(" ", "T")      # +0530 is +05:30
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
    if m:       # 21/12/2026 can only be the 21st and 12/21/2026 only December, whatever the rest of the file does
        one, two = int(m.group(1)), int(m.group(2))
        first = True if one > 12 >= two else False if two > 12 >= one else day_first
        if first is not None:
            got = _iso(int(m.group(3)), two if first else one, one if first else two)
            return got, got is not None
    return None, not re.search(r"\d", text)        # words with no number in them never were a date


def read_csv(path: str, default_channel: str | None = None, default_owner: str | None = None,
             name_labels: bool = False, sent_words=(), tally: dict | None = None) -> tuple[list[dict], list[dict]]:
    """(rows to import, rows left out with the reason). Rows are numbered as a spreadsheet shows them."""
    with open(path, "rb") as f:
        return parse_csv(f.read(), default_channel, default_owner, name_labels, sent_words, tally)


def parse_csv(data: bytes, default_channel: str | None = None, default_owner: str | None = None,
              name_labels: bool = False, sent_words=(), tally: dict | None = None) -> tuple[list[dict], list[dict]]:
    """The same for a file's bytes, so the dashboard and the command line read a file exactly alike. A row may carry
    "warnings": things about it a person should know that didn't stop it (a date that couldn't be read).

    The registry shows a person by their label, and keeps no name otherwise. `name_labels` makes "Name, Company" the
    label of a row that has none, for somebody who would rather recognise the list than keep names out of it.

    `sent_words` are statuses of this file that mean a message went out, beyond the ones known here ("Stage 3").
    `tally`, when given, is filled with how each status of the file was read: {"Completed": ["sent", 12], ...}."""
    if default_channel and default_channel not in CHANNELS:
        raise ValueError(f"channel must be one of {', '.join(CHANNELS)}")
    text = decode(data)
    if not text.strip():
        raise ValueError("the file is empty")
    rows, skipped = [], []
    table, header, found = _table(text)
    also = {w.strip().lower() for w in sent_words if isinstance(w, str) and w.strip()}
    lines = [(n, cells) for n, cells in enumerate(table[header + 1:], header + 2)]       # as a spreadsheet numbers them

    def get(cells, field):
        for i in found.get(field, ()):
            if i < len(cells) and cells[i].strip():
                return cells[i].strip()
        return ""

    def count(status, read):
        if tally is not None and status:
            shown = next((k for k in tally if k.lower() == status.lower()), status[:40])
            tally[shown] = [read, tally.get(shown, [read, 0])[1] + 1]

    # A "Sent?" or "Contacted" column that holds yes and no is a status, not a date.
    marks = [get(c, "sent_at").lower() for _, c in lines]
    flagged = any(marks) and all(m in _YES or m in _NO for m in marks if m)
    asked = table[header][found["sent_at"][0]].strip() if flagged else ""
    day_first = None if flagged else _day_first([get(c, "sent_at") or get(c, "status") for _, c in lines])
    for line, r in lines:
        if not any(v.strip() for v in r):
            continue                                 # a blank line in the middle of the file
        status, stop, mark = get(r, "status"), False, get(r, "sent_at").lower() if flagged else ""
        if "status" in found and _STOP.search(status):
            stop = True
            count(status, "do not contact")
        elif flagged and mark not in _YES and not ("status" in found and status and not mark):
            skipped.append({"line": line, "reason": f"the {asked[:30]!r} column " + ("says no" if mark else "is empty")
                                                    + " in this row, so it isn't known to be sent"})
            count(status, "left out")
            continue
        elif "status" in found and not (flagged and mark in _YES and not status):
            if not status:
                skipped.append({"line": line, "reason": "no status in this row, so it isn't known to be sent"})
                continue
            low = status.lower()
            sent = low in also or low in _YES or (low not in _NO and not _NOT_SENT.search(status)
                                                  and bool(_SENT.search(status)))
            count(status, "sent" if sent else "left out")
            if not sent:
                skipped.append({"line": line, "reason": f"status {status[:30]!r} is not a sent message"})
                continue
        when, understood = (None, True) if flagged else _date(get(r, "sent_at"), day_first)
        counted = None
        if not flagged and _SERIAL.fullmatch(get(r, "sent_at")) and 25569 <= float(get(r, "sent_at")) <= 73050:
            # a cell saved without its date format: 46377 is 21 December 2026
            when = (date(1899, 12, 30) + timedelta(days=int(float(get(r, "sent_at"))))).isoformat()
            understood, counted = True, f"the date {get(r, 'sent_at')!r} is a spreadsheet's day number, read as {when}"
        if not when and understood:
            when, understood = _date(status, day_first)
            understood = understood or not get(r, "sent_at")
        name = get(r, "name") or " ".join(x for x in (get(r, "first"), get(r, "last")) if x)
        ids = {"email": get(r, "email"), "linkedin": get(r, "linkedin"), "x": get(r, "x"), "name": name,
               "org": get(r, "org")}
        if _X_LINK.search(ids["linkedin"]) and not ids["x"]:       # an X profile in a column called "Profile"
            ids["x"], ids["linkedin"] = ids["linkedin"], ""
        link = get(r, "link")                        # a "URL" column: it is what it says it is, or it is ignored
        if "linkedin.com/" in link.lower():
            ids["linkedin"] = ids["linkedin"] or link
        elif _X_LINK.search(link):
            ids["x"] = ids["x"] or link
        row = {
            "line": line,
            "identifiers": ids,
            "channel": (get(r, "channel") or default_channel or "").lower(),
            "owner": get(r, "owner") or default_owner or "",
            "sent_at": when,
            "label": get(r, "label") or (", ".join(x for x in (name, get(r, "org")) if x) if name_labels else "") or None,
            "same_as": get(r, "same_as") or None,
            "distinct": get(r, "distinct") or None,
        }
        if stop:
            row["stop"] = True          # they asked not to be contacted: carried over, whoever wrote to them
        elif counted:
            row["warnings"] = [counted]
        elif not understood:
            row["warnings"] = [f"the date {(get(r, 'sent_at') or status)[:30]!r} could be read two ways or not at all; "
                               "today's date is recorded instead"]
        rows.append(row)
    return rows, skipped
