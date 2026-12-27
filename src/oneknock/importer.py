"""Read a CSV of past outreach into rows the registry can import.

A column is recognised by its name and by what is in it. Case and punctuation in names are ignored.

  email      email, e-mail address, email id, work email, emails, mail, to, recipient: any name with "email" in it,
             and any column whose cells are addresses. A cell with several addresses gives them all
  linkedin   linkedin, linkedin url, person linkedin url, profile: any name with "linkedin" in it
  x          x, twitter, x (twitter), x handle, twitter handle, handle
  (either)   url, link: a LinkedIn or X profile link is recognised by what it says; any other link is ignored
  name       name, full name, contact name (or first name + last name)
  org        org, organisation, organization, company, company name, employer, account name
  channel    channel                    (or pass a default for the whole file)
  owner      owner, operator, sender, sent by    (or pass a default for the whole file)
  status     status, stage, lead status: any name ending in "status" or "stage"
  sent       sent, sent?, contacted, emailed, email sent, date sent, sent at, connected on, last contacted
                                        each cell says yes, no or a date; a date means it was sent that day
  date       date, at                   when it was sent, in a file that says so no other way
  label      label                      optional text shown on the dashboard
  reply      reply                      none, replied or signed_up; empty leaves it as it is
  same_as    same_as                    a record number, to settle a row the preview sent to review
  distinct   distinct                   yes, to say a look-alike is a different person

In a profile column only a profile counts: a link, "in/name" or "@handle". A word there ("connected", "sent") is read
as what it says about sending, never as somebody's profile.

The line that names the columns need not be the first: an export that starts with a few lines of notes (LinkedIn's
list of connections does) is read from the line that names the most columns we know.

Was the message sent? Each row is decided by what its own cells say, in this order:
  - "unsubscribed", "opted out", "do not contact", "stop": recorded as do not contact, so the opt-out isn't lost;
  - any cell that says no ("no", "queued", "draft", "not sent", "to be contacted", "bounced", "n/a"): left out;
  - any cell that says yes ("sent", "emailed", "contacted", "replied", "invited", "yes", a tick, a date): contacted;
  - a cell that says something else ("Lead", "Stage 3"): left out, and quoted in the report;
  - nothing at all in the columns about sending, when the file has such columns: left out.
A file with no column about sending is a plain list of people who were contacted, and every row counts. Rows are left
out rather than guessed because history is what was sent, not what was planned, and a person wrongly marked as
contacted is blocked for the whole team. The preview counts the rows under each value and says how it was read;
`sent_words` names further values of a file that mean a message went out.

Files are read the way spreadsheets write them: UTF-8 with or without a mark, UTF-16 ("Unicode text"), or the Windows
code page; separated by commas, semicolons or tabs. A date that isn't ISO is read when it can only mean one day
("21 Dec 2026", "21/12/2026"); one that could mean two ("03/04/2026" in a file with nothing to tell which comes first)
is reported, and the row is recorded with today's date.
"""
from __future__ import annotations

import csv
import io
import re
from datetime import date, datetime, timedelta

from .identity import CHANNELS, REPLIES

_EXACT = {          # a header's letters, lower case (see _key), for the columns that are not about who or whether
    "name": ("name", "fullname", "contactname", "personname", "leadname", "prospectname", "recipientname"),
    "first": ("firstname", "first", "givenname", "forename"),
    "last": ("lastname", "last", "surname", "familyname"),
    "org": ("org", "organisation", "organization", "company", "companyname", "organisationname", "organizationname",
            "employer", "accountname", "currentcompany", "companynameforemails"),
    "channel": ("channel",),
    "owner": ("owner", "operator", "sender", "sentby", "contactedby"),
    "label": ("label",),
    "reply": ("reply",),
    "same_as": ("sameas",),
    "distinct": ("distinct",),
    "date": ("date", "at"),
    "link": ("url", "link", "profilelink", "socialurl"),
}
_EMAIL_NAMES = ("email", "emailaddress", "emailid", "workemail", "primaryemail", "contactemail", "mail", "to",
                "recipient", "address")          # in this order when a file has several
_WHEN_NAMES = ("sent", "sentat", "senton", "datesent", "sentdate", "contacted", "contactedat", "contactedon",
               "datecontacted", "lastcontacted", "lastcontact", "connectedon", "emailed", "emailedon", "emailsent",
               "messaged", "messagesent", "reachedout", "outreachsent", "invited", "invitesent", "requestsent")
_READS = {"email": "an email address", "linkedin": "a LinkedIn profile", "x": "an X handle", "link": "a profile link",
          "name": "the name", "first": "the first name", "last": "the last name", "org": "the organisation",
          "channel": "the channel", "owner": "the owner", "status": "a status", "when": "sent: yes, no or a date",
          "date": "the date", "label": "the label", "reply": "what came of it", "same_as": "same_as", "distinct": "distinct"}
_YES = {"yes", "y", "true", "1", "x", "\u2713", "\u2714", "\u2705", "\u2611"}
_NO = {"no", "n", "false", "0", "-", "\u2013", "\u2014", "\u2717", "\u2718", "\u274c", "n/a", "na", "none", "nope",
       "not yet", "tbd", "later"}
# What an address checker says about an address. A column of these is not about whether a message went out.
_CHECKED = {"verified", "unverified", "valid", "invalid", "unavailable", "unknown", "guessed", "extrapolated",
            "catch-all", "catchall", "accept all", "accept-all", "risky", "deliverable", "undeliverable",
            "user managed", "likely to engage", "new data available", "ok"}
_VERB = (r"(?:sent|emailed|e-mailed|mailed|contacted|messaged|reached|delivered|done|posted|requested|connected|called|"
         r"invited|completed?|finished)")
_STOP = re.compile(r"\b(?:unsub(?:scribed?)?|opt(?:ed)?[ -]?out|do[ -]not[ -](?:contact|e-?mail|mail|message|call)|"
                   r"don'?t (?:contact|e-?mail|mail|message|call)|dnc|asked (?:us )?to stop|said stop|stop)\b", re.I)
_NOT_SENT = re.compile(r"\b(?:queued?|pending|drafts?|planned|scheduled|todo|to[ -]do|skipped|rejected|failed|bounced|"
                       r"abandoned|cancell?ed|unsent|undelivered|uncontacted|unmessaged|"
                       r"(?:not|never|no|to be|will be|yet to be|wasn't|isn't|hasn't been|haven't)(?: yet)?(?: been)? "
                       + _VERB + r")\b", re.I)
_SENT = re.compile(r"\b(?:" + _VERB[3:-1] + r"|resent|re-sent|replied|responded|answered|followed up|reached out|booked|"
                   r"opened|clicked|interested|accepted|in conversation|(?:reply|response|answer) received|"
                   r"(?:received|got) (?:a |an )?(?:reply|response|answer)|no (?:reply|response|answer)|"
                   r"awaiting (?:reply|response))\b", re.I)
# These patterns meet whatever somebody uploads, and while one is being matched nothing else in the server runs. Each
# must take time in proportion to the text: no two repeats of one kind side by side, and _ADDRESS starts only where a
# word starts. (Tried from every letter, 50 KB without an @ in it took minutes.)
_ENDS_NO = re.compile(r"[:=?\-\u2013\u2014(]\s*(?:no|n|false|not yet|none|0)\s*\)?$", re.I)       # "Sent: no"
_ENDS_YES = re.compile(r"[:=?\-\u2013\u2014(]\s*(?:yes|y|true|1)\s*\)?$", re.I)
_ADDRESS = re.compile(r"(?<![^@\s,;<>()\"'])[^@\s,;<>()\"']{1,64}@[^@\s,;<>()\"']+\.[^@\s,;<>()\"'.]+")
_PROFILE = re.compile(r"linkedin\.com/(?:in|pub)/[^/\s?#]+|^/?in/[^/\s?#]+/?$", re.I)
_AT_HANDLE = re.compile(r"^@\w{1,15}$")
_BARE_HANDLE = re.compile(r"^\w{2,15}$")
# Words found in a profile column of a tracker that are about the outreach, not a handle. "sent" is a valid X handle.
_NOT_A_HANDLE = {"sent", "dm", "dmed", "connected", "connect", "pending", "requested", "request", "invited", "accepted",
                 "followed", "following", "follow", "replied", "done", "contacted", "messaged", "emailed", "queued",
                 "draft", "yes", "no", "y", "n", "na", "none", "todo", "tbd", "later", "skip", "skipped", "x"}
_DATE = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?: ?(?:Z|[+-]\d{2}:?\d{2}))?)?")
_ZONE = re.compile(r" ?([+-]\d{2}):?(\d{2})$")
_SERIAL = re.compile(r"\d{5}(?:\.\d+)?")        # a date as a spreadsheet counts it: days since the end of 1899
_X_LINK = re.compile(r"(?:^|[/.@])(?:x|twitter)\.com/", re.I)


MAX_COLUMNS = 2000      # more than any tool exports; each is compared with every name we know
MAX_ALIKE = 20          # columns of one kind that are read: twenty for email addresses is already a strange file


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


_DATELIKE = re.compile(r"\d{1,4}[/.\-]\d{1,2}[/.\-]\d{1,4}|\d{1,2}\s+[A-Za-z]{3,9}\.?,?\s+\d{2,4}|[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{2,4}")
_HALF_DAY = re.compile(r"(\d{4}-\d{2}-\d{2})[T ](\d{1,2}):(\d{2})(?::(\d{2}))?\s*([AaPp])\.?[Mm]\.?")


def _role(key: str) -> str | None:
    """What a column is, going by its name alone. Whether it really holds that is checked against its cells."""
    for role, names in _EXACT.items():
        if key in names:
            return role
    if key.endswith(("status", "stage")) or key in ("outcome", "result"):
        return "status"
    if key in _WHEN_NAMES or key.startswith(("sent", "contacted", "emailed", "messaged")) or key.endswith("sent"):
        return "when"
    if "linkedin" in key or key in ("li", "liurl", "liprofile"):
        return "linkedin"
    if key in ("profile", "profileurl"):
        return "link"
    if key in ("x", "twitter", "handle", "xtwitter", "twitterx") or "twitter" in key \
            or key.startswith(("xhandle", "xurl", "xusername", "xprofile", "xaccount")):
        return "x"
    if key in _EMAIL_NAMES or "email" in key or key.endswith("mail"):
        return "email"
    return None


def _x_cell(cell: str, bare: bool) -> str:
    """The X handle a cell holds, or nothing. A word is a handle only where the column plainly lists handles."""
    v = cell.strip()
    if _AT_HANDLE.match(v) or _X_LINK.search(v):
        return v
    return v if bare and _BARE_HANDLE.match(v) and v.lower() not in _NOT_A_HANDLE else ""


def _said(cell: str, day_first: bool | None, also=frozenset(), dated: bool = False) -> tuple[str, str | None, bool]:
    """What one cell of a column about sending says: ("yes", the day if it gives one, whether that day was
    understood), ("no", ...), ("stop", ...), ("empty", ...) or ("unclear", ...) for text that says neither.
    `dated` is for a column that may hold dates: there a date means "sent that day"."""
    v = cell.strip()
    if not v:
        return "empty", None, True
    low, words = v.lower(), re.sub(r"(?<=[a-z])(?=[A-Z])", " ", v)          # emailsUnsubscribed is two words
    if _STOP.search(words):
        return "stop", None, True
    if low in also or low in _YES or _ENDS_YES.search(v):
        return "yes", None, True
    if low in _NO or _ENDS_NO.search(v) or re.match(r"no\s*(?:$|[(,;:.\-])", low) or _NOT_SENT.search(words):
        return "no", None, True
    if dated and _SERIAL.fullmatch(v) and 25569 <= float(v) <= 73050:       # 46377 is 21 December 2026
        return "yes", (date(1899, 12, 30) + timedelta(days=int(float(v)))).isoformat(), True
    half = _HALF_DAY.search(v)                                              # 2026-12-21 10:30 PM
    if half:
        hour = int(half.group(2)) % 12 + (12 if half.group(5).lower() == "p" else 0)
        v = v.replace(half.group(0), f"{half.group(1)}T{hour:02d}:{half.group(3)}:{half.group(4) or '00'}")
    when, understood = _date(v, day_first)
    if when:
        return "yes", when, True
    if _SENT.search(words):
        return "yes", None, True
    if dated and not understood and _DATELIKE.search(v):                    # a date, but which day?
        return "yes", None, False
    return "unclear", None, True


def _channel_of(text: str, default: str | None) -> str:
    low = text.strip().lower()
    if not low:
        return (default or "").lower()
    if low in CHANNELS:
        return low
    if "linkedin" in low or "inmail" in low:
        return "linkedin"
    if "twitter" in low or "tweet" in low or re.fullmatch(r"x(?:[ /(].*)?", low):
        return "x"
    return "email" if "mail" in low else "other"


def _table(text: str):
    """(every line as cells, which line names the columns, what each column is by its name). Commas, semicolons and
    tabs are each tried (Excel writes semicolons in much of Europe). The line is looked for among the first twenty,
    because an export may start with notes or a title: it is the one that names the most columns we know, so a title
    line with one familiar word in it does not hide the real one below."""
    best, broken, readings = None, None, []
    for delimiter in (",", ";", "\t"):
        try:
            rows = list(csv.reader(io.StringIO(text, newline=""), delimiter=delimiter))
        except csv.Error as e:          # cut at the wrong character, a quote can swallow the file into one cell
            broken = e
            continue
        readings.append((rows, delimiter))
        for i, cells in enumerate(rows[:20]):
            roles = [_role(_key(h)) if h.strip() else None for h in cells[:MAX_COLUMNS]]
            score = sum(r is not None for r in roles)
            if any(r in ("email", "linkedin", "x", "link", "name", "first") for r in roles) and (
                    best is None or score > best[0]):
                best = (score, rows, i, roles, delimiter)
    if best is None:
        # No line names a column we know: the names may be in another language. The first line is taken for the
        # names if what stands under them are addresses or profiles.
        for rows, delimiter in readings:
            i = next((n for n, cells in enumerate(rows) if any(c.strip() for c in cells)), None)
            person = lambda cells: any(_ADDRESS.search(c) or _PROFILE.search(c) for c in cells)       # noqa: E731
            if i is not None and not person(rows[i]) and any(person(cells) for cells in rows[i + 1:i + 200]):
                best = (0, rows, i, [None] * len(rows[i]), delimiter)
                break
    if best is None and broken:
        raise broken
    if best is None:
        raise ValueError("no column this importer recognises as an identifier (email, linkedin, x, name). The file "
                         "needs a line that names its columns, for example: email,name,company,status")
    _, rows, header, roles, delimiter = best
    width = len(rows[header])
    for n, cells in enumerate(rows[header + 1:], header + 2):
        for cell in cells:              # an opening quote that never closes takes the following rows into one cell
            if cell.count("\n") >= 3 and sum(line.count(delimiter) >= width - 1 for line in cell.split("\n")) >= 3:
                raise ValueError(f"line {n}: a quotation mark is opened and never closed, so the lines after it ran "
                                 "together into one cell and would be lost. Close or remove it, and import again")
    return rows, header, roles


def read_csv(path: str, default_channel: str | None = None, default_owner: str | None = None,
             name_labels: bool = False, sent_words=(), tally: dict | None = None,
             report: dict | None = None) -> tuple[list[dict], list[dict]]:
    """(rows to import, rows left out with the reason). Rows are numbered as a spreadsheet shows them."""
    with open(path, "rb") as f:
        return parse_csv(f.read(), default_channel, default_owner, name_labels, sent_words, tally, report)


def parse_csv(data: bytes, default_channel: str | None = None, default_owner: str | None = None,
              name_labels: bool = False, sent_words=(), tally: dict | None = None,
              report: dict | None = None) -> tuple[list[dict], list[dict]]:
    """The same for a file's bytes, so the dashboard and the command line read a file exactly alike. A row may carry
    "warnings": things about it a person should know that didn't stop it (a date that couldn't be read), and "also":
    further addresses of the same person, to be remembered with them.

    The registry shows a person by their label, and keeps no name otherwise. `name_labels` makes "Name, Company" the
    label of a row that has none, for somebody who would rather recognise the list than keep names out of it.

    `sent_words` are values of this file that mean a message went out, beyond the ones known here ("Stage 3").
    `tally`, when given, is filled with how each value about sending was read: {"Completed": ["sent", 12], ...}.
    `report`, when given, is told which column was read as what ("columns") and how many of the rows to import
    have a name but no address or profile ("weak_only")."""
    if default_channel and default_channel not in CHANNELS:
        raise ValueError(f"channel must be one of {', '.join(CHANNELS)}")
    text = decode(data)
    if not text.strip():
        raise ValueError("the file is empty")
    table, header, roles = _table(text)
    names = [h.strip() for h in table[header]]
    if len(names) > MAX_COLUMNS:
        raise ValueError(f"this file has {len(names)} columns, and the importer reads files of up to {MAX_COLUMNS}. "
                         "Keep the ones that say who was contacted and when, and import that")
    lines = [(n, [c.strip() for c in cells]) for n, cells in enumerate(table[header + 1:], header + 2)]
    columns: list[list[str]] = [[] for _ in names]              # what stands in each, gathered in one pass
    for _, cells in lines:
        for held, c in zip(columns, cells):
            if c:
                held.append(c)
    also = frozenset(w.strip().lower() for w in sent_words if isinstance(w, str) and w.strip())

    # ---- what each column really holds. A name is a claim; the cells settle it.
    bare_x = set()
    for i, role in enumerate(roles):
        filled = columns[i]
        share = lambda test: sum(bool(test(c)) for c in filled) * 2 >= len(filled) > 0        # noqa: E731
        about = lambda c: _said(c, None, also)[0] in ("yes", "no", "stop")                    # noqa: E731
        if role == "email" and not any(_ADDRESS.search(c) for c in filled):
            roles[i] = "when" if share(about) else None                 # "Email Sent": TRUE/FALSE; a postal Address
        elif role == "linkedin" and not any(_PROFILE.search(c) for c in filled):
            roles[i] = "when" if share(about) else None                 # "LinkedIn": connected / sent / -
        elif role == "x":
            words = [c for c in filled if not (_AT_HANDLE.match(c) or _X_LINK.search(c))]
            if not words:
                pass
            elif share(lambda c: c.lower() in _NOT_A_HANDLE or about(c)):
                roles[i] = "when"
            elif all(_BARE_HANDLE.match(c) for c in words):
                bare_x.add(i)                                           # a column of handles written without the @
            elif len(words) == len(filled):
                roles[i] = None
        elif role == "link" and not any(_PROFILE.search(c) or _X_LINK.search(c) for c in filled):
            roles[i] = None
        elif role == "status" and filled and all(c.lower() in _CHECKED for c in filled):
            roles[i] = None                                             # whether an address was verified
        elif role is None and names[i] if i < len(names) else False:    # a name we don't know: by what is in it
            if share(_ADDRESS.search):
                roles[i] = "email"
            elif share(_PROFILE.search):
                roles[i] = "linkedin"
            elif share(lambda c: _AT_HANDLE.match(c) or _X_LINK.search(c)):
                roles[i] = "x"
    if not any(r in ("email", "linkedin", "x", "link", "name", "first") for r in roles):
        raise ValueError("no column this importer recognises as an identifier (email, linkedin, x, name). The file "
                         "needs a line that names its columns, for example: email,name,company,status")
    keys = [_key(n) for n in names]
    order = lambda i: (_EMAIL_NAMES.index(keys[i]) if keys[i] in _EMAIL_NAMES else len(_EMAIL_NAMES), i)   # noqa: E731
    cols = {role: sorted((i for i, r in enumerate(roles) if r == role), key=order) for role in set(roles) if role}
    for role, those in cols.items():
        for i in those[MAX_ALIKE:]:
            roles[i] = None             # and the report says they were not read
        del those[MAX_ALIKE:]
    if report is not None:
        report["columns"] = [{"name": n, "read": _READS.get(roles[i])} for i, n in enumerate(names) if n]

    def get(cells, role):
        for i in cols.get(role, ()):
            if i < len(cells) and cells[i]:
                return cells[i]
        return ""

    counts: dict = {}

    def count(i, value, read):
        if tally is not None and value:
            shown = value[:40] if roles[i] == "status" else f"{names[i][:30]}: {value[:40]}"
            counts.setdefault((shown.lower(), read), [shown, 0])[1] += 1

    about = [i for role in ("status", "when") for i in cols.get(role, ())]
    # A column about sending on one channel ("LinkedIn", "Email sent", "X DM?") says nothing about the others.
    via = {i: "linkedin" if "linkedin" in keys[i] else "x" if "twitter" in keys[i] or keys[i] in ("x", "xdm", "xsent")
           else "email" if "mail" in keys[i] else None for i in about}
    samples = [cells[i] for _, cells in lines for i in about + cols.get("date", []) if i < len(cells) and cells[i]]
    day_first = _day_first(samples)
    dated = any(get(cells, "date") for _, cells in lines)
    rows, skipped = [], []
    for line, r in lines:
        if not any(r):
            continue                                 # a blank line in the middle of the file
        # ---- was it sent? Every cell about sending has its say. "Stop" outranks everything. A "no" outranks a
        # "yes", unless it stands in a column about one channel (LinkedIn: no) beside a yes for another.
        said = [(i, r[i], *_said(r[i], day_first, also, dated=roles[i] == "when")) for i in about if i < len(r)]
        verdicts = {v for _, _, v, _, _ in said}
        stop = "stop" in verdicts
        refusal = next(((i, value) for i, value, verdict, _, _ in said if verdict == "no" and not via[i]), None)
        if not refusal and "yes" not in verdicts:
            refusal = next(((i, value) for i, value, verdict, _, _ in said if verdict == "no"), None)
        sent = stop or (not refusal and "yes" in verdicts)
        when, understood, unread, on = None, True, "", ""
        for i, value, verdict, day, clear in said:
            count(i, value, "do not contact" if verdict == "stop" else "" if verdict == "empty" else
                  "sent" if verdict == "yes" and sent and not stop else "left out")
            if verdict == "yes" and when is None and (day or not clear):
                when, understood, unread = day, clear, "" if clear else value
            if verdict == "yes" and not on:
                on = via[i] or ""
        if not sent:
            unclear = next(((i, value) for i, value, verdict, _, _ in said if verdict == "unclear"), None)
            if refusal:
                i, value = refusal
                skipped.append({"line": line, "reason": f"{names[i][:30]} {value[:30]!r} is not a sent message"
                                if roles[i] == "status" else f"the {names[i][:30]!r} column says {value[:30]!r} in "
                                                             "this row, so it isn't known to be sent"})
                continue
            if unclear:
                skipped.append({"line": line, "reason": f"{names[unclear[0]][:30]} {unclear[1][:30]!r} doesn't say "
                                                        "whether a message went out"})
                continue
            if about:
                skipped.append({"line": line, "reason": "no status in this row, so it isn't known to be sent"
                                if "status" in cols else "nothing in this row says a message went out"})
                continue
            if dated and not get(r, "date"):
                skipped.append({"line": line, "reason": "no date in this row, where other rows have one, so it isn't "
                                                        "known to be sent"})
                continue
        if when is None and understood and get(r, "date"):
            verdict, when, understood = _said(get(r, "date"), day_first, dated=True)
            understood = understood and verdict != "unclear"        # something is there, and it isn't a date we can read
            unread = "" if understood else get(r, "date")
            if verdict == "no" and not stop:
                skipped.append({"line": line, "reason": f"the date column says {get(r, 'date')[:30]!r} in this row, so "
                                                        "it isn't known to be sent"})
                continue
        # ---- who is it?
        notes = []
        found = []
        for i in cols.get("email", ()):
            if i < len(r) and r[i]:
                have = {f.lower() for f in found}
                found += [a for a in dict.fromkeys(_ADDRESS.findall(r[i])) if a.lower() not in have][:6] or (
                    [r[i]] if not found and keys[i] in _EMAIL_NAMES[:6] else [])     # not an address: the row says so
        profile = next((r[i] for i in cols.get("linkedin", ()) if i < len(r) and _PROFILE.search(r[i])), "")
        handle = next((h for i in cols.get("x", ()) if i < len(r) for h in [_x_cell(r[i], i in bare_x)] if h), "")
        for i in cols.get("linkedin", []) + cols.get("x", []):
            if i < len(r) and r[i] and r[i] not in (profile, handle) and not (profile and _PROFILE.search(r[i])) \
                    and not _x_cell(r[i], i in bare_x):
                notes.append(f"{r[i][:30]!r} in the {names[i][:30]!r} column is not a profile, so it was not used: "
                             "write a link, in/name or @handle")
        link = get(r, "link")                        # a "URL" column: it is what it says it is, or it is ignored
        if _PROFILE.search(link):
            profile = profile or link
        elif _X_LINK.search(link):
            handle = handle or link
        name = get(r, "name") or " ".join(x for x in (get(r, "first"), get(r, "last")) if x)
        row = {
            "line": line,
            "identifiers": {"email": found[0] if found else "", "linkedin": profile, "x": handle, "name": name,
                            "org": get(r, "org")},
            "channel": _channel_of(get(r, "channel"), on or default_channel),
            "owner": get(r, "owner") or default_owner or "",
            "sent_at": when,
            "label": get(r, "label") or (", ".join(x for x in (name, get(r, "org")) if x) if name_labels else "") or None,
            "same_as": get(r, "same_as") or None,
            "distinct": get(r, "distinct") or None,
        }
        if len(found) > 1:
            row["also"] = found[1:6]    # their other addresses: remembered with them, so a claim by any of them finds them
        if stop:
            row["stop"] = True          # they asked not to be contacted: carried over, whoever wrote to them
        elif not understood:
            notes.append(f"the date {unread[:30]!r} could be read two ways or not at all; today's date is recorded instead")
        elif when and _SERIAL.fullmatch(next((v for _, v, _, d, _ in said if d == when), get(r, "date"))):
            notes.append(f"the date {next((v for _, v, _, d, _ in said if d == when), get(r, 'date'))!r} is a "
                         f"spreadsheet's day number, read as {when}")
        came = get(r, "reply").strip().lower().replace(" ", "_").replace("-", "_")
        if came in REPLIES:
            row["reply"] = came
        elif came:
            notes.append(f"the reply {get(r, 'reply')[:30]!r} is not none, replied or signed_up, so it was not used")
        if notes:
            row["warnings"] = notes
        rows.append(row)
    # A profile or handle that several rows share, each with an address of its own, is an organisation's and not a
    # person's. Used, it would make one record of all of them, and one of them saying stop would stop them all.
    for kind in ("linkedin", "x"):
        owners: dict = {}
        for row in rows:
            value = row["identifiers"][kind].strip().lower().rstrip("/")
            if value:
                owners.setdefault(value, set()).add(row["identifiers"]["email"].lower() or id(row))
        for row in rows:
            value = row["identifiers"][kind].strip().lower().rstrip("/")
            if value and len(owners[value]) > 1:
                row.setdefault("warnings", []).append(
                    f"{row['identifiers'][kind][:40]!r} is on {len(owners[value])} rows with different addresses, so "
                    "it was not used: it looks like an organisation's, not this person's")
                row["identifiers"][kind] = ""
    if tally is not None:
        seen: dict = {}
        for (low, _read), (shown, n) in counts.items():
            seen[low] = seen.get(low, 0) + 1
        for (low, read), (shown, n) in counts.items():
            if read:
                tally[shown if seen[low] == 1 else f"{shown} [{read}]"] = [read, n]
    if report is not None:
        report["weak_only"] = sum(1 for row in rows if not any(row["identifiers"][k] for k in ("email", "linkedin", "x")))
    return rows, skipped
