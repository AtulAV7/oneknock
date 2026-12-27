"""The registry: who has been claimed, by whom, on which channel, and whether the message went out.

One SQLite file is the single source of truth. Every write runs inside `BEGIN IMMEDIATE`, which takes SQLite's
write lock before anything is read, so two claims for the same person are decided one after the other, never at
once. `holds.person_id` is a primary key, so even a bug in the code above it could not give one person two owners.

The rule the registry enforces is one person, one knock: once somebody holds a person (a live claim, or a sent
message) nobody else can claim them on any channel.
"""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
from datetime import datetime, timezone
from urllib.parse import quote

from .identity import CHANNELS, FIELDS, REPLIES, Alias, fingerprint, identify

DEFAULT_TTL_HOURS = 72
UNDO_MINUTES = 15           # how long "sent" can be taken back by whoever recorded it; after that it is permanent
IMPORT_UNDO_MINUTES = 60    # how long an import can be taken back as a whole by whoever made it
MIN_FREE_BYTES = 200 * 1024 * 1024      # of the disk: with less, nothing that grows is taken, so "stop" still can be
_FIELD = {"email": "email address", "linkedin": "LinkedIn profile", "x": "X handle"}
# A look-alike in one of these states is a question for a person. An expired claim counts: its holder can still record
# a message, so a second operator must not be waved through without the question.
_RISKY = ("claimed", "sent", "do_not_contact", "expired")
MAX_LOOKALIKES = 50     # each one is compared with the others, so a crowd of them would stall the server
_CROWD = "too many people here share this name and organisation to compare; leave out the name"
_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9 ._-]{0,39}|[A-Za-z0-9._%+'-]*@[A-Za-z0-9.-]{1,190})$")

SCHEMA = """
CREATE TABLE IF NOT EXISTS persons(
  id INTEGER PRIMARY KEY,
  label TEXT,                                   -- optional, typed by an operator, erased on do-not-contact
  dnc INTEGER NOT NULL DEFAULT 0,
  reply TEXT,                                   -- NULL (no reply yet), replied or signed_up
  merged_into INTEGER REFERENCES persons(id),
  created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS aliases(
  id INTEGER PRIMARY KEY,
  person_id INTEGER NOT NULL REFERENCES persons(id),
  kind TEXT NOT NULL,
  fp TEXT NOT NULL,                             -- fingerprint of the normalised identifier, never the identifier
  strong INTEGER NOT NULL,
  hint TEXT,
  created_at REAL NOT NULL);
CREATE UNIQUE INDEX IF NOT EXISTS alias_strong ON aliases(fp) WHERE strong = 1;
CREATE UNIQUE INDEX IF NOT EXISTS alias_weak ON aliases(fp, person_id) WHERE strong = 0;
CREATE INDEX IF NOT EXISTS alias_person ON aliases(person_id);
CREATE TABLE IF NOT EXISTS holds(
  person_id INTEGER PRIMARY KEY REFERENCES persons(id),
  owner TEXT NOT NULL,
  channel TEXT NOT NULL,
  state TEXT NOT NULL CHECK (state IN ('claimed', 'sent')),
  claimed_at REAL NOT NULL,
  expires_at REAL,
  sent_at REAL,
  pressed_at REAL);                              -- when "sent" was recorded by hand: what an undo goes by
CREATE TABLE IF NOT EXISTS touches(
  id INTEGER PRIMARY KEY, person_id INTEGER NOT NULL, owner TEXT NOT NULL, channel TEXT NOT NULL,
  note TEXT, at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS events(
  id INTEGER PRIMARY KEY, at REAL NOT NULL, actor TEXT, action TEXT NOT NULL, person_id INTEGER, detail TEXT);
CREATE TABLE IF NOT EXISTS distinct_pairs(         -- a person decided these two look-alikes are different people,
  a INTEGER NOT NULL, b INTEGER NOT NULL,          -- going by `kinds` of likeness ('*': any, from before kinds were kept)
  kinds TEXT NOT NULL DEFAULT '*', PRIMARY KEY (a, b));
CREATE TABLE IF NOT EXISTS operators(
  name TEXT PRIMARY KEY, token_sha256 TEXT NOT NULL UNIQUE, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS imports(                -- each import that was applied. Kept: its number is never reused
  id INTEGER PRIMARY KEY, actor TEXT NOT NULL, at REAL NOT NULL, rows INTEGER NOT NULL,
  event_from INTEGER NOT NULL, event_to INTEGER NOT NULL,      -- the events it logged have ids in (from, to]
  undone_at REAL, closed INTEGER NOT NULL DEFAULT 0);          -- closed: can't be taken back any more
CREATE TABLE IF NOT EXISTS import_log(             -- what it wrote, row by row, kept only while it can be taken back
  import_id INTEGER NOT NULL, person_id INTEGER NOT NULL, made INTEGER NOT NULL, label_set INTEGER NOT NULL,
  dnc INTEGER NOT NULL,                            -- they were on do-not-contact already: only identifiers were added
  alias_from INTEGER NOT NULL, alias_to INTEGER NOT NULL,      -- the aliases this row added have ids in (from, to]
  before TEXT, hold TEXT, touch INTEGER,
  reply TEXT);                                     -- what came of it, before the row and after
CREATE INDEX IF NOT EXISTS import_log_id ON import_log(import_id);
CREATE INDEX IF NOT EXISTS holds_owner ON holds(owner);
CREATE INDEX IF NOT EXISTS holds_state ON holds(state, expires_at);
CREATE INDEX IF NOT EXISTS persons_dnc ON persons(id) WHERE dnc = 1;
CREATE INDEX IF NOT EXISTS events_double ON events(id) WHERE action = 'double_hold';
CREATE INDEX IF NOT EXISTS touches_person ON touches(person_id);
"""

# How each state the dashboard filters by reads in SQL. It must say exactly what _view() says.
_STATE_SQL = {
    "do_not_contact": "p.dnc = 1",
    "free": "p.dnc = 0 AND h.person_id IS NULL",
    "sent": "p.dnc = 0 AND h.state = 'sent'",
    "claimed": "p.dnc = 0 AND h.state = 'claimed' AND h.expires_at > :now",
    "expired": "p.dnc = 0 AND h.state = 'claimed' AND h.expires_at <= :now",
}


class Invalid(ValueError):
    """The request can't be acted on as given (no usable identifier, unknown channel, bad operator name)."""


class Gone(Exception):
    """The database file is no longer there: a project that was deleted, or a file removed under a running server."""


class Full(Invalid):
    """A hosted project's list has reached its size limit. Nothing is wrong with what was sent."""


class WrongPepper(ValueError):
    """This database was made with another ONEKNOCK_PEPPER, so nothing in it would match."""


def seal(c, pepper: str | None):
    """Fingerprints are keyed by the pepper. Opened with a different one (a restore on a new machine, a mistyped or
    missing setting) every fingerprint differs: everybody reads as free and "do not contact" is forgotten, while the
    list looks as full as ever. So each database remembers which pepper made it, and refuses any other.
    A database from before this check adopts the pepper it is first opened with."""
    want = hmac.new((pepper or "").encode(), b"oneknock: the pepper that made this database", hashlib.sha256).hexdigest()
    r = c.execute("SELECT value FROM meta WHERE key = 'pepper'").fetchone()
    if r is None:
        c.execute("INSERT INTO meta(key, value) VALUES ('pepper', ?)", (want,))
    elif not hmac.compare_digest(r["value"], want):
        raise WrongPepper("this database was made with a different ONEKNOCK_PEPPER"
                          + ("" if pepper else " and none is set now")
                          + ". With the wrong one nobody in it would match: everybody would read as free and "
                            "\"do not contact\" would be forgotten. Start again with the pepper it was made with.")


def room(path) -> None:
    """Before something that makes a file grow: is there disk left for it? A disk that fills up fails every write,
    "stop" and signing in among them, so growth is refused while there is still room for those."""
    try:
        free = shutil.disk_usage(os.path.dirname(os.path.abspath(str(path)))).free
    except OSError:
        return
    if free < MIN_FREE_BYTES:
        raise Full("the server's disk is nearly full, so nothing new can be recorded; tell whoever runs it")


def _iso(t: float | None) -> str | None:
    try:
        return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds") if t else None
    except (ValueError, OverflowError, OSError):      # a time no calendar has: never let it break a whole list
        return None


def _flag(value, what: str) -> bool:
    """Only a real true or false. The text "false" is not false, and was once read as true."""
    if value is None:
        return False
    if not isinstance(value, bool):
        raise Invalid(f"{what} must be true or false")
    return value


def _record(value, what: str = "person_id") -> int | None:
    """A record number, or None. `true` is not record 1 and 2.9 is not record 2."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value < 2 ** 62:
        raise Invalid(f"{what} must be a record number")
    return value


def _line(value, what: str, limit: int) -> str | None:
    """Optional free text as one clean line: no control characters, which a terminal would act on."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise Invalid(f"{what} must be text")
    return " ".join("".join(ch if ch.isprintable() else " " for ch in value).split())[:limit].strip() or None


def _count(value, what: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        try:
            value = int(str(value).strip())
        except ValueError:
            raise Invalid(f"{what} must be a whole number") from None
    if not 0 < value < 10 ** 9:
        raise Invalid(f"{what} must be a whole number above 0")
    return value


def _channel(value, optional: bool = False):
    if value is None and optional:
        return None
    if not isinstance(value, str) or value not in CHANNELS:
        raise Invalid(f"channel must be one of {', '.join(CHANNELS)}")
    return value


def clean_owner(name: str) -> str:
    name = name.strip() if isinstance(name, str) else ""
    if "@" in name:                 # an address is one mailbox however it is capitalised: one owner, not two
        name = name.lower()
    if not _OWNER.match(name):
        raise Invalid("operator name must be 1 to 40 letters, digits, spaces, dots, dashes or underscores, or an email address")
    return name


_WRITERS: dict[str, threading.Lock] = {}
_WRITERS_GUARD = threading.Lock()


def _writer(path: str) -> threading.Lock:
    """One writer at a time per database file inside this process. SQLite serialises writers anyway, but by making
    each one sleep and retry; queueing them here keeps the slowest claim fast when many arrive together."""
    with _WRITERS_GUARD:
        return _WRITERS.setdefault(os.path.abspath(path), threading.Lock())


class Store:
    """One SQLite file. Every write takes the write lock before it reads anything."""

    SCHEMA = SCHEMA
    COLUMNS: tuple = ()      # (table, column, "ALTER TABLE ... ADD COLUMN ..."): CREATE TABLE IF NOT EXISTS adds none

    def __init__(self, path, clock=time.time, create: bool = True):
        """The file is made here, when `create` allows, and never afterwards: a connection that found it missing
        used to make an empty one in its place, which answers "free" for everybody and, for a project that had just
        been deleted, left a new list behind."""
        self.path, self.clock = str(path), clock
        new = not os.path.exists(self.path)
        if new and not create:
            raise Gone(self.path)
        with contextlib.nullcontext() if new else self._still_there(), _writer(self.path):
            c = self._connect(make=new)
            try:
                if new:      # ours alone from the start; SQLite gives its -wal and -shm files the same permissions
                    with contextlib.suppress(OSError):
                        os.chmod(self.path, 0o600)
                with contextlib.suppress(sqlite3.OperationalError):   # another process is switching it right now
                    c.execute("PRAGMA journal_mode=WAL")
                c.execute("BEGIN IMMEDIATE")
                for stmt in self.SCHEMA.split(";"):
                    if stmt.strip():
                        c.execute(stmt)
                for table, column, ddl in self.COLUMNS:      # a database made by an earlier version
                    if column not in {r["name"] for r in c.execute(f"PRAGMA table_info({table})")}:
                        c.execute(ddl)
                self._opened(c)
                c.execute("COMMIT")
            finally:
                c.close()

    def _opened(self, c) -> None:
        """Last step of opening, inside the same transaction as the schema: a place to refuse the file."""

    def _connect(self, make: bool = False) -> sqlite3.Connection:
        uri = "file:" + quote(os.path.abspath(self.path)) + ("?mode=rwc" if make else "?mode=rw")
        try:
            c = sqlite3.connect(uri, uri=True, timeout=30, isolation_level=None)
        except sqlite3.OperationalError:
            if not make and not os.path.exists(self.path):
                raise Gone(self.path) from None
            raise
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA busy_timeout=30000")
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("PRAGMA secure_delete=ON")     # what is erased is overwritten in the file, on any SQLite build
        return c

    def _settle(self) -> None:
        """After erasing: fold the write-ahead log into the database file and empty it, so the erased text isn't
        left behind in old pages there. Best effort: a busy database does it at its next quiet checkpoint."""
        c = self._connect()
        try:
            c.execute("PRAGMA busy_timeout=250")
            with contextlib.suppress(sqlite3.Error):
                c.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
        finally:
            c.close()

    @contextlib.contextmanager
    def _still_there(self):
        """A project's owner can delete its list while somebody is in the middle of reading or writing it. SQLite then
        fails in whatever words fit ("disk I/O error"); what has happened is that the list is gone."""
        try:
            yield
        except sqlite3.Error:
            if os.path.exists(self.path):
                raise
            raise Gone(self.path) from None

    @contextlib.contextmanager
    def _tx(self, write: bool = True):
        with self._still_there():
            c = self._connect()            # opened before queueing: only the transaction itself is one at a time
            try:
                with _writer(self.path) if write else contextlib.nullcontext():
                    try:
                        c.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                        yield c
                        c.execute("COMMIT")
                    except BaseException:
                        with contextlib.suppress(sqlite3.Error):
                            c.execute("ROLLBACK")
                        raise
            finally:
                c.close()


class Registry(Store):
    COLUMNS = (("distinct_pairs", "kinds", "ALTER TABLE distinct_pairs ADD COLUMN kinds TEXT NOT NULL DEFAULT '*'"),
               ("holds", "pressed_at", "ALTER TABLE holds ADD COLUMN pressed_at REAL"),
               ("persons", "reply", "ALTER TABLE persons ADD COLUMN reply TEXT"),
               ("import_log", "reply", "ALTER TABLE import_log ADD COLUMN reply TEXT"))

    def __init__(self, path, pepper: str | None = None, clock=time.time, max_bytes: int | None = None,
                 check_pepper: bool = True, create: bool = True):
        """`check_pepper=False` is for upkeep that never reads or writes a fingerprint (erasing old labels)."""
        self.pepper, self.max_bytes, self._check_pepper = pepper or None, max_bytes, check_pepper
        super().__init__(path, clock, create)

    def _opened(self, c) -> None:
        if self._check_pepper:
            seal(c, self.pepper)

    # ---- plumbing

    def _room(self):
        """Before anything that makes the file grow without end: a claim, an import, a follow-up. Not before "stop",
        and not before the first "sent" on a claim: those two are what keeps a person from a second knock, they are
        small, and there are only as many of them as there are claims."""
        if self.max_bytes and not os.path.exists(self.path):
            raise Gone(self.path)
        if self.max_bytes and os.path.getsize(self.path) > self.max_bytes:
            raise Full("this project's list is full; delete the project or write to us")
        room(self.path)

    @staticmethod
    def _top(c, table: str) -> int:
        """The highest id handed out in `table` so far: rows added after this have a higher one."""
        return c.execute(f"SELECT COALESCE(MAX(id), 0) m FROM {table}").fetchone()["m"]

    @staticmethod
    def _tidy(c, now: float) -> None:
        """What an import wrote is kept only while it can be taken back. Imports are numbered in the order they
        were made, so the oldest one's notes are looked at, and no more when those are still wanted."""
        for _ in range(100):
            r = c.execute("SELECT i.id, i.at FROM import_log l JOIN imports i ON i.id = l.import_id "
                          "ORDER BY l.import_id LIMIT 1").fetchone()
            if not r or 0 <= now - r["at"] <= IMPORT_UNDO_MINUTES * 60:
                return
            c.execute("DELETE FROM import_log WHERE import_id = ?", (r["id"],))

    def _aliases(self, raw: dict, strict: bool = False) -> tuple[list[tuple[Alias, str]], list[str]]:
        """`strict` is for asking and claiming: an address or profile that was given but can't be used is an error
        there, not something to leave out. Left out, the claim would rest on whatever else was typed (a name, say),
        the person would be told "granted", and a teammate asking by the right address would be told "free"."""
        unknown = [str(k)[:40] for k in raw if k not in FIELDS] if isinstance(raw, dict) else []
        if unknown and strict:              # "Email" or "twitter" used to be dropped, and the claim made without it
            raise Invalid(f"unknown identifier {', '.join(map(repr, unknown))}: the fields are email, linkedin, x, "
                          "name and org")
        aliases, ignored = identify(raw or {})
        bad = [_FIELD[k] for k in ignored if k in _FIELD] if strict else []
        if bad:
            raise Invalid("can't use the " + " or the ".join(bad) + " as written, so nothing was done for this "
                          "person: correct it, or leave it out")
        if not aliases:
            raise Invalid("give at least one usable identifier: an email address, a LinkedIn profile, an X handle, "
                          "or a full name together with an organisation")
        return [(a, fingerprint(a, self.pepper)) for a in aliases], ignored

    @staticmethod
    def _matches(c, fps) -> tuple[set[int], dict[int, set[str]]]:
        """(records that share a strong identifier with this request, records that share only a weak key with it).
        The second says for each record in what way it looks alike: by name and organisation, by an address apart
        from its +tag, or both."""
        strong, weak = set(), {}
        for a, fp in fps:
            for r in c.execute("SELECT person_id FROM aliases WHERE fp = ? AND strong = ?", (fp, int(a.strong))):
                if a.strong:
                    strong.add(r["person_id"])
                else:
                    weak.setdefault(r["person_id"], set()).add(a.kind)
        return strong, {p: kinds for p, kinds in weak.items() if p not in strong}

    @staticmethod
    def _distinct(c, a: int, b: int, kinds: set[str]) -> None:
        """A person said these two records are different people, having been shown that they look alike by `kinds`.
        Only that is settled: a likeness of another kind that turns up later is asked about again."""
        pair = (min(a, b), max(a, b))
        r = c.execute("SELECT kinds FROM distinct_pairs WHERE a = ? AND b = ?", pair).fetchone()
        had = set(r["kinds"].split(",")) if r else set()
        if "*" not in had:
            c.execute("INSERT OR REPLACE INTO distinct_pairs(a, b, kinds) VALUES (?, ?, ?)",
                      (*pair, ",".join(sorted(had | set(kinds)))))

    @staticmethod
    def _event(c, now, actor, action, pid, **detail):
        c.execute("INSERT INTO events(at, actor, action, person_id, detail) VALUES (?,?,?,?,?)",
                  (now, actor, action, pid, json.dumps(detail) if detail else None))

    @staticmethod
    def _view(c, pid: int, now: float) -> dict:
        p = c.execute("SELECT * FROM persons WHERE id = ?", (pid,)).fetchone()
        h = c.execute("SELECT * FROM holds WHERE person_id = ?", (pid,)).fetchone()
        al = c.execute("SELECT kind, hint FROM aliases WHERE person_id = ? AND kind != 'email_loose' ORDER BY id",
                       (pid,)).fetchall()
        if p["dnc"]:
            state = "do_not_contact"
        elif not h:
            state = "free"
        elif h["state"] == "sent":
            state = "sent"
        else:
            state = "claimed" if h["expires_at"] > now else "expired"
        undo = Registry._undo_until(c, pid, h, now) if state == "sent" else None
        return {"person_id": pid, "label": p["label"], "state": state, "reply": p["reply"],
                "owner": h["owner"] if h else None, "channel": h["channel"] if h else None,
                "claimed_at": _iso(h["claimed_at"]) if h else None,
                "expires_at": _iso(h["expires_at"]) if h and h["state"] == "claimed" else None,
                "sent_at": _iso(h["sent_at"]) if h else None,
                **({"undo_until": _iso(undo)} if undo else {}),     # only while "sent" can still be taken back
                "known_by": [{"kind": a["kind"], "hint": a["hint"]} for a in al]}

    @staticmethod
    def _undo_until(c, pid: int, h, now: float) -> float | None:
        """Until when the holder may take this "sent" back, or None. Only what `sent` itself recorded can be, and
        the hold says when that was: imported history has no such moment, and stays."""
        pressed = h["pressed_at"]
        if pressed is None or not 0 <= now - pressed <= UNDO_MINUTES * 60:
            return None
        return pressed + UNDO_MINUTES * 60

    @staticmethod
    def _blocked(view: dict, owner: str | None) -> bool:
        """Would this person refuse a claim by `owner`?"""
        return view["state"] == "do_not_contact" or (view["state"] in ("claimed", "sent") and view["owner"] != owner)

    def _attach(self, c, pid, fps, now):
        for a, fp in fps:
            c.execute("INSERT OR IGNORE INTO aliases(person_id, kind, fp, strong, hint, created_at) VALUES (?,?,?,?,?,?)",
                      (pid, a.kind, fp, int(a.strong), a.hint, now))

    def _merge(self, c, pids: list[int], actor: str, now: float, doubles: list | None = None) -> int:
        """Two records turned out to be one person (a claim named identifiers of both). The oldest record survives.
        `doubles` collects each case where two operators had both been cleared, for the caller to say so."""
        target = pids[0]
        for other in pids[1:]:
            c.execute("UPDATE OR IGNORE aliases SET person_id = ? WHERE person_id = ?", (target, other))
            c.execute("DELETE FROM aliases WHERE person_id = ?", (other,))
            ht = c.execute("SELECT * FROM holds WHERE person_id = ?", (target,)).fetchone()
            ho = c.execute("SELECT * FROM holds WHERE person_id = ?", (other,)).fetchone()
            if ho:
                live_t = ht and (ht["state"] == "sent" or ht["expires_at"] > now)
                live_o = ho["state"] == "sent" or ho["expires_at"] > now

                def rank(h):   # a sent message outranks a claim; then whoever was first
                    return (0 if h["state"] == "sent" else 1, h["sent_at"] or h["claimed_at"])
                if not ht or not live_t or (live_o and rank(ho) < rank(ht)):
                    keep, lose = ho, ht
                else:
                    keep, lose = ht, ho
                if lose and live_t and live_o and lose["owner"] != keep["owner"]:
                    # both people had already been given a go-ahead before anyone knew they were one person
                    self._event(c, now, actor, "double_hold", target, kept=keep["owner"], lost=lose["owner"],
                                lost_state=lose["state"], lost_channel=lose["channel"])
                    if doubles is not None:
                        doubles.append({"kept": keep["owner"], "lost": lose["owner"], "lost_state": lose["state"],
                                        "lost_channel": lose["channel"]})
                expires = keep["expires_at"]
                if lose and lose["owner"] == keep["owner"] and keep["state"] == lose["state"] == "claimed":
                    expires = max(expires, lose["expires_at"])     # the holder was promised the later of the two
                c.execute("DELETE FROM holds WHERE person_id IN (?, ?)", (target, other))
                c.execute("INSERT INTO holds(person_id, owner, channel, state, claimed_at, expires_at, sent_at, pressed_at) "
                          "VALUES (?,?,?,?,?,?,?,?)", (target, keep["owner"], keep["channel"], keep["state"],
                                                       keep["claimed_at"], expires, keep["sent_at"], keep["pressed_at"]))
            c.execute("UPDATE touches SET person_id = ? WHERE person_id = ?", (target, other))
            c.execute("DELETE FROM distinct_pairs WHERE a = ? OR b = ?", (other, other))
            o = c.execute("SELECT label, dnc, reply FROM persons WHERE id = ?", (other,)).fetchone()
            c.execute("UPDATE persons SET dnc = MAX(dnc, ?), label = COALESCE(label, ?), "
                      "reply = NULLIF(MAX(COALESCE(reply, ''), COALESCE(?, '')), '') WHERE id = ?",   # signed_up sorts after replied
                      (o["dnc"], o["label"], o["reply"], target))
            c.execute("UPDATE persons SET merged_into = ?, label = NULL WHERE id = ?", (target, other))
            c.execute("UPDATE persons SET merged_into = ? WHERE merged_into = ?", (target, other))   # every old number
            self._event(c, now, actor, "merge", target, absorbed=other)                               # stays one hop away
        if c.execute("SELECT dnc FROM persons WHERE id = ?", (target,)).fetchone()["dnc"]:
            c.execute("DELETE FROM holds WHERE person_id = ? AND state = 'claimed'", (target,))
            c.execute("UPDATE persons SET label = NULL, reply = NULL WHERE id = ?", (target,))
            c.execute("UPDATE aliases SET hint = NULL WHERE person_id = ?", (target,))
            c.execute("UPDATE touches SET note = NULL WHERE person_id = ? AND note NOT LIKE 'imported by %'", (target,))
        return target

    def _lookalikes(self, c, pid: int | None, weak: dict[int, set[str]], now: float) -> list[dict]:
        """Records that share only a weak key with this request, minus those a person already ruled out. Ruled out
        for the way they look alike now: "a different Asha Rao" does not answer for an address that later turns out
        to be the other record's but for a +tag."""
        if len(weak) > MAX_LOOKALIKES:
            raise Invalid(_CROWD)
        out = []
        for w in sorted(set(weak) - {pid}):
            if pid is not None:
                r = c.execute("SELECT kinds FROM distinct_pairs WHERE a = ? AND b = ?", (min(pid, w), max(pid, w))).fetchone()
                if r and (r["kinds"] == "*" or weak[w] <= set(r["kinds"].split(","))):
                    continue
            out.append(self._view(c, w, now))
        return out

    @staticmethod
    def _same_record(c, pid: int | None, fps, lookalikes: list[dict], owner: str | None) -> int | None:
        """A request that carries nothing but a name and organisation, meeting a record that holds nothing but that
        same name and organisation, is that record again, as long as it is the asker's own or nobody's. (Held by
        somebody else it stays a question: two people can share a name and an employer.)"""
        if pid is not None or not lookalikes or any(a.strong for a, _ in fps):
            return None

        def usable(v):
            if v["state"] == "do_not_contact" or (v["state"] in ("claimed", "sent") and v["owner"] != owner):
                return False
            return not c.execute("SELECT 1 FROM aliases WHERE person_id = ? AND strong = 1", (v["person_id"],)).fetchone()
        mine = [v["person_id"] for v in lookalikes if usable(v)]
        if len(mine) != 1:
            return None
        for v in lookalikes:        # every other look-alike must already have been ruled a different person
            o = v["person_id"]
            if o != mine[0] and not c.execute("SELECT 1 FROM distinct_pairs WHERE a = ? AND b = ?",
                                              (min(o, mine[0]), max(o, mine[0]))).fetchone():
                return None
        return mine[0]

    @staticmethod
    def _resolve(c, pid: int) -> int | None:
        for _ in range(50):
            r = c.execute("SELECT merged_into FROM persons WHERE id = ?", (pid,)).fetchone()
            if not r:
                return None
            if r["merged_into"] is None:
                return pid
            if r["merged_into"] == pid:         # taken back with the import that added them: nobody's number now
                return None
            pid = r["merged_into"]
        return None

    def _locate(self, c, person_id, raw, owner: str) -> int | None:
        if person_id is not None:
            return self._resolve(c, _record(person_id))
        fps, _ = self._aliases(raw)
        strong, weak = self._matches(c, fps)
        if len(strong) > 1:         # identifiers of two records: the one on do-not-contact first, then the caller's own
            dnc = [p for p in strong if c.execute("SELECT dnc FROM persons WHERE id = ?", (p,)).fetchone()["dnc"]]
            mine = [p for p in strong if (c.execute("SELECT owner FROM holds WHERE person_id = ?", (p,)).fetchone()
                                          or {"owner": None})["owner"] == owner]
            return min(dnc or mine or strong)
        if strong:
            return min(strong)
        # a record known only by name and organisation can be found again by exactly that, by its holder
        return self._same_record(c, None, fps, self._lookalikes(c, None, weak, self.clock()), owner)

    # ---- the four things an operator or an agent does

    def check(self, raw: dict, viewer: str | None = None) -> dict:
        """Read-only: is this person free? Never reserves anything; use `claim` before contacting."""
        fps, ignored = self._aliases(raw, strict=True)
        with self._tx(write=False) as c:
            now = self.clock()
            strong, weak = self._matches(c, fps)
            sv = [dict(self._view(c, p, now), match="strong") for p in sorted(strong)]
            pid = min(strong) if strong else None        # of two records, the one a claim would join them into
            wv = [dict(v, match="weak") for v in self._lookalikes(c, pid, weak, now)]
            same = self._same_record(c, pid, fps, wv, viewer)                # a name-only record asked about by name only
            if same is not None:
                sv, wv = [dict(v, match="strong") for v in wv if v["person_id"] == same], []
        if any(v["state"] == "do_not_contact" for v in sv):
            verdict = "do_not_contact"
        elif any(self._blocked(v, viewer) for v in sv):
            verdict = "taken"
        elif any(v["state"] == "sent" for v in sv):
            verdict = "already_contacted"
        elif any(v["state"] == "claimed" for v in sv):
            verdict = "yours"
        elif any(v["state"] in _RISKY for v in wv):
            verdict = "possible_match"
        else:
            verdict = "free"
        return {"verdict": verdict, "matches": sv + wv, "ignored": ignored,
                "checked": [{"kind": a.kind, "hint": a.hint} for a, _ in fps]}

    def claim(self, owner: str, raw: dict, channel: str, label: str | None = None, override_weak: bool = False,
              ttl_hours: float = DEFAULT_TTL_HOURS, same_as: int | None = None) -> dict:
        """Reserve a person before contacting them. Atomic: of any number of simultaneous claims, one is granted.

        outcome is one of
          granted          you hold the person for `ttl_hours`; contact them, then call `sent`
          already_yours    you held them already and haven't recorded a message (the claim is refreshed)
          already_contacted  you, or another session of yours, already messaged them: not a go-ahead. A follow-up
                           the operator asks for needs no new claim; record it with `sent`
          taken            somebody else holds them or has contacted them: do not contact
          possible_match   a look-alike (same name and organisation, or the same address apart from a +tag) is
                           already held or on do-not-contact; nothing was reserved. A person looks at `matches`
                           and claims again with same_as=<person_id> (it is them) or override_weak (it isn't)
          do_not_contact   they asked not to be contacted

        Records are only ever linked by a strong identifier in common or by an operator saying so (same_as, or
        giving two strong identifiers in one claim). A name never links anything.
        """
        owner = clean_owner(owner)
        channel = _channel(channel)
        override_weak, same_as = _flag(override_weak, "override_weak"), _record(same_as, "same_as")
        if isinstance(ttl_hours, bool) or not isinstance(ttl_hours, (int, float)) or not 0.1 <= ttl_hours <= 24 * 30:
            raise Invalid("how long a claim lasts (hours, ttl_hours) must be a number from 0.1 to 720")    # NaN fails too
        self._room()
        label = _line(label, "label", 120)
        fps, ignored = self._aliases(raw, strict=True)
        doubles: list[dict] = []
        lapsed: dict | None = None
        with self._tx() as c:
            now = self.clock()
            self._tidy(c, now)
            strong, weak = self._matches(c, fps)
            if len(strong) > 1:
                self._merge(c, sorted(strong), owner, now, doubles)
                strong, weak = self._matches(c, fps)
            pid = next(iter(strong)) if strong else None
            lookalikes = self._lookalikes(c, pid, weak, now)
            if same_as is not None:
                target = self._resolve(c, same_as)
                if target is None:
                    raise Invalid("same_as names a record that doesn't exist")
                if target != pid and target not in weak:
                    # only a look-alike that was offered: a wrong number would join two unrelated people for good
                    raise Invalid(f"record {target} is not a look-alike of this person, so nothing was linked; "
                                  "check the number")
                if pid is not None and pid != target:
                    pid = self._merge(c, sorted([pid, target]), owner, now, doubles)
                else:
                    pid = target
                self._event(c, now, owner, "link", pid)
            elif lookalikes:
                same_record = self._same_record(c, pid, fps, lookalikes, owner)
                held_by_me = same_record is not None and any(
                    v["person_id"] == same_record and v["owner"] == owner and v["state"] != "free" for v in lookalikes)
                if same_record is not None and (not override_weak or held_by_me):
                    pid = same_record        # their own name-only record again, however the question was answered
                elif not override_weak:
                    risky = [dict(v, match="weak") for v in lookalikes if v["state"] in _RISKY]
                    if risky:
                        return {"outcome": "possible_match", "person": None, "matches": risky, "ignored": ignored}
            if pid is None:
                pid = c.execute("INSERT INTO persons(label, created_at) VALUES (?, ?)", (label, now)).lastrowid
            if override_weak:
                for v in lookalikes:
                    if v["person_id"] != pid:
                        self._distinct(c, pid, v["person_id"], weak[v["person_id"]])
            v = self._view(c, pid, now)
            self._attach(c, pid, fps, now)   # even a refused claim teaches the registry another name for them
            if v["state"] == "do_not_contact":
                c.execute("UPDATE aliases SET hint = NULL WHERE person_id = ?", (pid,))      # and no hint of them
                outcome = "do_not_contact"
            elif v["state"] in ("claimed", "sent"):
                if v["owner"] != owner:
                    outcome = "taken"
                elif v["state"] == "sent":
                    outcome = "already_contacted"
                else:
                    outcome = "already_yours"     # refreshed, never shortened
                    c.execute("UPDATE holds SET expires_at = MAX(expires_at, ?) WHERE person_id = ?",
                              (now + ttl_hours * 3600, pid))
            else:
                if v["state"] == "expired" and v["owner"] != owner:
                    # Somebody else held them and let the claim run out. Nothing says a message never went, so the
                    # new holder is told whose claim it was and can ask before writing.
                    lapsed = {"owner": v["owner"], "channel": v["channel"], "expired_at": v["expires_at"]}
                c.execute("DELETE FROM holds WHERE person_id = ?", (pid,))      # an expired claim, if any
                c.execute("INSERT INTO holds(person_id, owner, channel, state, claimed_at, expires_at) "
                          "VALUES (?,?,?,?,?,?)", (pid, owner, channel, "claimed", now, now + ttl_hours * 3600))
                outcome = "granted"
            if label and outcome in ("granted", "already_yours", "already_contacted"):
                c.execute("UPDATE persons SET label = COALESCE(label, ?) WHERE id = ?", (label, pid))
            self._event(c, now, owner, "claim:" + outcome, pid, channel=channel,
                        **({"after": lapsed["owner"]} if lapsed else {}))
            out = {"outcome": outcome, "person": self._view(c, pid, now), "matches": [], "ignored": ignored}
            if doubles:         # this claim is what showed two operators had both been cleared for one person
                out["double_hold"] = doubles
            if lapsed:
                out["lapsed"] = lapsed
            return out

    def sent(self, owner: str, person_id: int | None = None, raw: dict | None = None, channel: str | None = None,
             note: str | None = None) -> dict:
        """Record that the message went out. Only the holder can; there is no sending without a claim."""
        owner = clean_owner(owner)
        channel, note, person_id = _channel(channel, optional=True), _line(note, "note", 200), _record(person_id)
        with self._tx() as c:
            now = self.clock()
            pid = self._locate(c, person_id, raw, owner)
            if pid is None:
                return {"outcome": "not_found", "person": None}
            v = self._view(c, pid, now)
            if v["state"] == "do_not_contact":
                return {"outcome": "do_not_contact", "person": v}
            if v["owner"] != owner or v["state"] == "free":
                return {"outcome": "not_yours", "person": v}
            if v["state"] == "sent":
                self._room()        # a follow-up needs room; the first message on a claim is always recorded
            ch = channel or v["channel"]
            if raw:                 # the holder may name another identifier of theirs while recording
                with contextlib.suppress(Invalid):
                    self._attach(c, pid, self._aliases(raw)[0], now)
            first = v["state"] != "sent"        # the record shows the channel the first message went out on
            c.execute("UPDATE holds SET state = 'sent', sent_at = COALESCE(sent_at, ?), expires_at = NULL, "
                      "pressed_at = CASE WHEN ? THEN ? ELSE pressed_at END, "
                      "channel = CASE WHEN ? THEN ? ELSE channel END WHERE person_id = ?", (now, first, now, first, ch, pid))
            c.execute("INSERT INTO touches(person_id, owner, channel, note, at) VALUES (?,?,?,?,?)",
                      (pid, owner, ch, note, now))
            self._event(c, now, owner, "sent", pid, channel=ch)
            return {"outcome": "recorded", "person": self._view(c, pid, now)}

    def unsend(self, owner: str, person_id: int | None = None) -> dict:
        """Take back a "sent" that was recorded by mistake: the wrong row, or a message that didn't go after all.

        Only by whoever recorded it, and only for UNDO_MINUTES. The person is held again as an unused claim, so
        nobody else is let in by the correction. After that a record of a message stays for good: it is what tells
        the rest of the team this person has heard from us.

        It takes back one thing. If a follow-up was recorded since, that is what goes and the first message stays.
        If the record also holds somebody else's message (two records that turned out to be one person), the
        person stays contacted, by them.
          undone       taken back; `person` shows what the record says now
          too_late     it was recorded longer ago than that, or by an import
          not_yours    somebody else's, or nothing was recorded as sent
        """
        owner, person_id = clean_owner(owner), _record(person_id)
        with self._tx() as c:
            now = self.clock()
            pid = self._locate(c, person_id, None, owner)
            if pid is None:
                return {"outcome": "not_found", "person": None}
            v = self._view(c, pid, now)
            h = c.execute("SELECT * FROM holds WHERE person_id = ?", (pid,)).fetchone()
            if v["state"] != "sent" or v["owner"] != owner:
                return {"outcome": "do_not_contact" if v["state"] == "do_not_contact" else "not_yours", "person": v}
            if not v.get("undo_until"):
                return {"outcome": "too_late", "person": v}
            # What was recorded by hand since "sent" was pressed. Never what an import recorded: that is history.
            hand = "person_id = ? AND owner = ? AND at >= ? AND (note IS NULL OR note NOT LIKE 'imported by %')"
            mine = c.execute(f"SELECT id FROM touches WHERE {hand} ORDER BY at, id", (pid, owner, h["pressed_at"])).fetchall()
            if len(mine) > 1:           # a follow-up since: only that is taken back
                c.execute("DELETE FROM touches WHERE id = ?", (mine[-1]["id"],))
                self._event(c, now, owner, "unsent", pid, follow_up=True)
                return {"outcome": "undone", "person": self._view(c, pid, now)}
            c.execute(f"DELETE FROM touches WHERE {hand}", (pid, owner, h["pressed_at"]))
            other = c.execute("SELECT owner, channel, at FROM touches WHERE person_id = ? ORDER BY at DESC, id DESC "
                              "LIMIT 1", (pid,)).fetchone()
            if other:                   # another message is on this record (a teammate's, or history): they have
                c.execute("UPDATE holds SET owner = ?, channel = ?, sent_at = ?, pressed_at = NULL WHERE person_id = ?",
                          (other["owner"], other["channel"], other["at"], pid))        # heard from us, and stay so
                self._event(c, now, owner, "unsent", pid, now_held_by=other["owner"])
            else:
                c.execute("UPDATE holds SET state = 'claimed', sent_at = NULL, pressed_at = NULL, expires_at = ? "
                          "WHERE person_id = ?", (now + DEFAULT_TTL_HOURS * 3600, pid))
                c.execute("UPDATE persons SET reply = NULL WHERE id = ?", (pid,))      # no message, so no reply to it
                self._event(c, now, owner, "unsent", pid)
            return {"outcome": "undone", "person": self._view(c, pid, now)}

    def renew(self, owner: str, person_id: int | None = None, ttl_hours: float = DEFAULT_TTL_HOURS) -> dict:
        """Hold again, by record number, a person whose claim of yours ran out unused or is about to. The list shows
        no address to type a second time. Only your own claim: anybody else is claimed by their identifiers, so the
        look-alike check runs.
          granted            yours again, for `ttl_hours`
          possible_match     a look-alike turned up while the claim was lapsed; nothing is reserved. Claim them by
                             their identifiers, where that question can be answered
          already_contacted  you have recorded a message to them
          not_yours          somebody else holds them now, or you never did
          do_not_contact     they said stop in the meantime
        """
        owner, person_id = clean_owner(owner), _record(person_id)
        if isinstance(ttl_hours, bool) or not isinstance(ttl_hours, (int, float)) or not 0.1 <= ttl_hours <= 24 * 30:
            raise Invalid("how long a claim lasts (hours, ttl_hours) must be a number from 0.1 to 720")
        with self._tx() as c:
            now = self.clock()
            pid = self._locate(c, person_id, None, owner)
            if pid is None:
                return {"outcome": "not_found", "person": None}
            v = self._view(c, pid, now)
            if v["state"] == "do_not_contact":
                return {"outcome": "do_not_contact", "person": v}
            if v["owner"] != owner or v["state"] == "free":
                return {"outcome": "not_yours", "person": v}
            if v["state"] == "sent":
                return {"outcome": "already_contacted", "person": v}
            if v["state"] == "expired":
                # While the claim was lapsed a look-alike may have been claimed, contacted or stopped. A claim by
                # identifiers would ask about them, so this asks too: the answer is given by claiming that way.
                weak: dict[int, set[str]] = {}
                for a in c.execute("SELECT kind, fp FROM aliases WHERE person_id = ? AND strong = 0", (pid,)).fetchall():
                    for o in c.execute("SELECT person_id FROM aliases WHERE fp = ? AND strong = 0 AND person_id != ?",
                                       (a["fp"], pid)):
                        weak.setdefault(o["person_id"], set()).add(a["kind"])
                risky = [dict(m, match="weak") for m in self._lookalikes(c, pid, weak, now) if m["state"] in _RISKY]
                if risky:
                    return {"outcome": "possible_match", "person": None, "matches": risky}
            c.execute("UPDATE holds SET expires_at = MAX(expires_at, ?) WHERE person_id = ?", (now + ttl_hours * 3600, pid))
            self._event(c, now, owner, "claim:granted", pid, channel=v["channel"], renewed=True)
            return {"outcome": "granted", "person": self._view(c, pid, now)}

    def release(self, owner: str, person_id: int | None = None, raw: dict | None = None, force: bool = False) -> dict:
        """Give up a claim you haven't used, so somebody else can take the person. `force` is for whoever runs the
        list (a project's owner): it frees a claim whose holder has left or gone quiet. Never a sent message."""
        owner = clean_owner(owner)
        with self._tx() as c:
            now = self.clock()
            pid = self._locate(c, _record(person_id), raw, owner)
            if pid is None:
                return {"outcome": "not_found", "person": None}
            v = self._view(c, pid, now)
            if (v["owner"] != owner and not (force and v["owner"])) or v["state"] in ("free", "do_not_contact"):
                return {"outcome": "not_yours", "person": v}
            if v["state"] == "sent":
                return {"outcome": "already_sent", "person": v}
            c.execute("DELETE FROM holds WHERE person_id = ?", (pid,))
            self._event(c, now, owner, "release", pid, **({"held_by": v["owner"]} if v["owner"] != owner else {}))
            return {"outcome": "released", "person": self._view(c, pid, now)}

    def reply(self, actor: str, reply: str, person_id: int | None = None, raw: dict | None = None) -> dict:
        """What came of a message: none, replied or signed_up. Anyone on the team may record it, whoever sent it."""
        actor, person_id = clean_owner(actor), _record(person_id)
        if not isinstance(reply, str) or reply not in REPLIES:
            raise Invalid(f"reply must be one of {', '.join(REPLIES)}")
        with self._tx() as c:
            now = self.clock()
            pid = self._locate(c, person_id, raw, actor)
            if pid is None:
                return {"outcome": "not_found", "person": None}
            v = self._view(c, pid, now)
            if v["state"] != "sent":
                return {"outcome": "do_not_contact" if v["state"] == "do_not_contact" else "not_contacted", "person": v}
            c.execute("UPDATE persons SET reply = ? WHERE id = ?", (None if reply == "none" else reply, pid))
            self._event(c, now, actor, "reply", pid, reply=reply)
            return {"outcome": "recorded", "person": self._view(c, pid, now)}

    def suppress(self, actor: str, person_id: int | None = None, raw: dict | None = None) -> dict:
        """They said stop. Nobody can claim them again; the label goes, only fingerprints stay."""
        actor = clean_owner(actor)
        with self._tx() as c:
            now = self.clock()
            if person_id is not None:
                pid = self._resolve(c, _record(person_id))
                if pid is None:
                    return {"outcome": "not_found", "person": None}
            else:
                fps, _ = self._aliases(raw)
                strong, _weak = self._matches(c, fps)
                if len(strong) > 1:
                    pid = self._merge(c, sorted(strong), actor, now)
                elif strong:
                    pid = next(iter(strong))
                else:
                    pid = self._named(c, fps, _weak, actor, now)
                    if pid is None:
                        pid = c.execute("INSERT INTO persons(created_at) VALUES (?)", (now,)).lastrowid
                # every key, the look-alike ones too: the +tag address and the name of somebody who said stop must
                # raise the question for the next person who claims them
                self._attach(c, pid, fps, now)
            self._stop(c, actor, pid, now)
            out = {"outcome": "suppressed", "person": self._view(c, pid, now)}
        self._settle()
        return out

    def _named(self, c, fps, weak: dict, actor: str, now: float) -> int | None:
        """For "stop" given by name and organisation alone: the record to put it on, if there is one already. That
        is one this very name has stopped before (so saying it twice adds nobody), or else the caller's own
        name-only record."""
        if len(weak) > MAX_LOOKALIKES or any(a.strong for a, _ in fps):
            return None
        for w in sorted(weak):
            r = c.execute("SELECT dnc FROM persons WHERE id = ? AND merged_into IS NULL", (w,)).fetchone()
            if r and r["dnc"] and not c.execute("SELECT 1 FROM aliases WHERE person_id = ? AND strong = 1", (w,)).fetchone():
                return w
        return self._same_record(c, None, fps, self._lookalikes(c, None, weak, now), actor)

    def _stop(self, c, actor: str, pid: int, now: float) -> None:
        c.execute("UPDATE persons SET dnc = 1, label = NULL, reply = NULL WHERE id = ?", (pid,))
        c.execute("UPDATE aliases SET hint = NULL WHERE person_id = ?", (pid,))
        c.execute("UPDATE touches SET note = NULL WHERE person_id = ? AND note NOT LIKE 'imported by %'", (pid,))
        c.execute("DELETE FROM holds WHERE person_id = ? AND state = 'claimed'", (pid,))
        self._event(c, now, actor, "suppress", pid)

    # ---- history: outreach that happened before the registry existed

    def import_rows(self, actor: str, rows: list[dict], apply: bool = False) -> dict:
        """Bring past outreach in. Preview by default: the whole file is worked through in one transaction that is
        rolled back unless `apply` is set, so the preview is exactly what applying would do.

        Each row: {"identifiers": {...}, "owner": str, "channel": str, "sent_at": ISO string or None,
                   "label": str or None, "reply": none, replied, signed_up or empty}. Per-row outcome:
          imported         a new sent record
          updated          the same operator's record gained an identifier or a reply, or a claim became sent
          unchanged        already there (importing the same file twice changes nothing)
          conflict         somebody else already holds or contacted this person; left as it is
          review           the identity is ambiguous (see `reason`); nothing written. A person decides and
                           adds same_as=<record number> or distinct=yes to that row
          do_not_contact   they asked not to be contacted; left as it is
          invalid          no usable identifier, owner or channel
        Nothing is ever merged by an import.
        """
        actor = clean_owner(actor)
        self._room()
        results = []
        with self._still_there(), _writer(self.path):
            c = self._connect()
            try:
                c.execute("BEGIN IMMEDIATE")
                now = self.clock()
                first_event, journal, made = self._top(c, "events"), [], None
                for n, row in enumerate(rows, 1):
                    results.append(dict(self._import_one(c, actor, row, now, journal) if isinstance(row, dict) else
                                        {"outcome": "invalid", "reason": "this row is not a set of fields"}, row=n))
                if apply and journal:
                    # What this import wrote, kept for as long as it can be taken back, and no longer.
                    self._tidy(c, now)
                    made = c.execute("INSERT INTO imports(actor, at, rows, event_from, event_to) VALUES (?,?,?,?,?)",
                                     (actor, now, len(rows), first_event, self._top(c, "events"))).lastrowid
                    c.executemany("INSERT INTO import_log VALUES (?,?,?,?,?,?,?,?,?,?,?)", [
                        (made, j["person_id"], int(j["made"]), int(j["label_set"]), int(j["dnc"]), j["alias_from"],
                         j["alias_to"], json.dumps(j["before"]) if j["before"] else None,
                         json.dumps(j["hold"]) if j["hold"] else None, j["touch"],
                         json.dumps(j["reply"]) if j["reply"] else None) for j in journal])
                if apply:
                    self._event(c, now, actor, "import", None, rows=len(rows), **({"import_id": made} if made else {}))
                c.execute("COMMIT" if apply else "ROLLBACK")
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    c.execute("ROLLBACK")
                raise
            finally:
                c.close()
        summary: dict[str, int] = {}
        for r in results:
            summary[r["outcome"]] = summary.get(r["outcome"], 0) + 1
        return {"applied": bool(apply), "summary": summary, "rows": results, **({"import_id": made} if made else {})}

    def imports(self, actor: str) -> list[dict]:
        """The caller's own imports that can still be taken back, newest first."""
        actor = clean_owner(actor)
        with self._tx(write=False) as c:
            now = self.clock()
            return [{"import_id": r["id"], "at": _iso(r["at"]), "rows": r["rows"],
                     "until": _iso(r["at"] + IMPORT_UNDO_MINUTES * 60),
                     "minutes_left": max(0, int((r["at"] + IMPORT_UNDO_MINUTES * 60 - now) // 60))}
                    for r in c.execute("SELECT id, at, rows FROM imports WHERE actor = ? AND undone_at IS NULL AND "
                                       "closed = 0 AND at >= ? AND at <= ? ORDER BY id DESC LIMIT 50",
                                       (actor, now - IMPORT_UNDO_MINUTES * 60, now))]

    def undo_import(self, actor: str, import_id) -> dict:
        """Take a whole import back: the wrong file, or a file read the wrong way. Only whoever made it, and only for
        IMPORT_UNDO_MINUTES.

        Each person the import wrote something for is put back as they were before it: the record of a message
        goes, a claim it replaced is held again, the identifiers it added are forgotten, and somebody it added who
        is known by nothing else leaves the list. Whoever something has happened to since is left exactly as they
        are, and counted: a follow-up was recorded, they said stop, the record was joined with another, or a later
        import names them too. "Stop" is never taken back or narrowed: opt-outs the file carried stay, and so
        does every identifier the import added to somebody who is on do-not-contact.
          undone      with `undone` and `left`, the number of people each way
          too_late    longer ago than that, or taken back already
          not_yours   somebody else's import
        """
        actor, import_id = clean_owner(actor), _record(import_id, "import_id")
        if import_id is None:
            raise Invalid("import_id must be the number of an import")
        with self._tx() as c:
            now = self.clock()
            imp = c.execute("SELECT * FROM imports WHERE id = ?", (import_id,)).fetchone()
            if not imp:
                return {"outcome": "not_found"}
            if imp["actor"] != actor:
                return {"outcome": "not_yours"}
            self._tidy(c, now)
            if imp["undone_at"] is not None or imp["closed"] or not 0 <= now - imp["at"] <= IMPORT_UNDO_MINUTES * 60:
                return {"outcome": "too_late"}
            since = {r["person_id"] for r in c.execute(
                "SELECT person_id FROM events WHERE id > ? AND action = 'merge'", (imp["event_to"],))}
            since |= {r["person_id"] for r in c.execute(
                "SELECT DISTINCT person_id FROM import_log WHERE import_id > ?", (import_id,))}
            people: dict[int, list] = {}        # decided person by person: two rows of a file can be one person
            for j in c.execute("SELECT * FROM import_log WHERE import_id = ? ORDER BY rowid", (import_id,)):
                people.setdefault(j["person_id"], []).append(j)
            # the aliases one row added: its own range of ids, made at the import's own moment
            ours = "person_id = ? AND id > ? AND id <= ? AND created_at = ?"
            undone = left = 0
            for pid, entries in people.items():
                spans = [(pid, j["alias_from"], j["alias_to"], imp["at"]) for j in entries if j["alias_to"] > j["alias_from"]]
                wrote = next((j for j in entries if j["hold"]), None)       # at most one row of a file writes a hold
                replies = [json.loads(j["reply"]) for j in entries if j["reply"]]
                changed = any(was != then for was, then in replies)
                if not wrote and not changed and not any(j["made"] or j["label_set"] for j in entries) and not any(
                        c.execute(f"SELECT 1 FROM aliases WHERE {ours}", span).fetchone() for span in spans):
                    continue                    # the import changed nothing for them
                p = c.execute("SELECT dnc, merged_into, reply FROM persons WHERE id = ?", (pid,)).fetchone()
                if p is not None and p["dnc"] and all(j["dnc"] for j in entries):
                    # On do-not-contact before the import reached them: it only added identifiers, and those stay.
                    # A stop given since, by one of them, rests on it; a stop is never narrowed.
                    continue
                ok = p is not None and not p["dnc"] and p["merged_into"] is None and pid not in since
                if ok and replies:              # somebody has recorded since what came of the message
                    ok = p["reply"] == replies[-1][1]
                if ok and wrote:                # the hold and the message are still exactly what the import wrote
                    hold = json.loads(wrote["hold"])
                    h = c.execute("SELECT * FROM holds WHERE person_id = ?", (pid,)).fetchone()
                    ok = (h is not None and h["pressed_at"] is None and all(h[k] == v for k, v in hold.items())
                          and c.execute("SELECT 1 FROM touches WHERE id = ? AND person_id = ?",
                                        (wrote["touch"], pid)).fetchone() is not None
                          and c.execute("SELECT 1 FROM touches WHERE person_id = ? AND id > ?",
                                        (pid, wrote["touch"])).fetchone() is None)
                if not ok:
                    left += 1
                    continue
                if wrote:
                    c.execute("DELETE FROM touches WHERE id = ?", (wrote["touch"],))
                    c.execute("DELETE FROM holds WHERE person_id = ?", (pid,))
                    if wrote["before"]:         # the claim the import took over is held again, as it was
                        was = json.loads(wrote["before"])
                        c.execute("INSERT INTO holds(person_id, owner, channel, state, claimed_at, expires_at, sent_at, "
                                  "pressed_at) VALUES (?,?,?,?,?,?,?,?)",
                                  (pid, was["owner"], was["channel"], was["state"], was["claimed_at"],
                                   was["expires_at"], was["sent_at"], was["pressed_at"]))
                    # and the warning that their claim met an earlier message is no longer true
                    c.execute("DELETE FROM events WHERE id > ? AND id <= ? AND action = 'double_hold' AND person_id = ?",
                              (imp["event_from"], imp["event_to"], pid))
                if changed:
                    c.execute("UPDATE persons SET reply = ? WHERE id = ?", (replies[0][0], pid))
                for span in spans:
                    c.execute(f"DELETE FROM aliases WHERE {ours}", span)
                if any(j["label_set"] for j in entries):
                    c.execute("UPDATE persons SET label = NULL WHERE id = ?", (pid,))
                if any(j["made"] for j in entries) and not c.execute(
                        "SELECT 1 FROM aliases WHERE person_id = ? UNION ALL SELECT 1 FROM holds WHERE person_id = ? "
                        "UNION ALL SELECT 1 FROM touches WHERE person_id = ?", (pid, pid, pid)).fetchone():
                    # Nothing is left of them. The row stays, pointing at itself: it is in no list, and its number
                    # is never given to somebody else, because the activity log and a teammate's open page speak of
                    # people by their numbers.
                    c.execute("DELETE FROM distinct_pairs WHERE a = ? OR b = ?", (pid, pid))
                    c.execute("UPDATE persons SET merged_into = id, label = NULL WHERE id = ?", (pid,))
                undone += 1
            c.execute("UPDATE imports SET undone_at = ? WHERE id = ?", (now, import_id))
            c.execute("DELETE FROM import_log WHERE import_id = ?", (import_id,))
            self._event(c, now, actor, "import_undone", None, import_id=import_id, undone=undone, left=left)
        self._settle()
        return {"outcome": "undone", "undone": undone, "left": left}

    def _import_one(self, c, actor: str, row: dict, now: float, journal: list | None = None) -> dict:
        """One row's outcome, with "notes" for what a person should know that didn't stop the row."""
        notes: list[str] = []
        out = self._import_row(c, actor, row, now, notes, [] if journal is None else journal)
        return dict(out, notes=notes) if notes and out["outcome"] != "invalid" else out

    def _with_others(self, fps: list, row: dict) -> list:
        """The row's identifiers together with the person's other addresses, if the file listed several ("also").
        Given together they are one person, so a later claim by any of them finds the record."""
        seen = {fp for _, fp in fps}
        for extra in (row.get("also") or [])[:5] if isinstance(row.get("also"), list) else []:
            for a in identify({"email": extra})[0] if isinstance(extra, str) else []:
                fp = fingerprint(a, self.pepper)
                if fp not in seen:
                    seen.add(fp)
                    fps.append((a, fp))
        return fps

    def _import_row(self, c, actor: str, row: dict, now: float, notes: list[str], journal: list) -> dict:
        """`journal` is told what was written for whom, so that the import can be taken back (see undo_import)."""
        if row.get("stop") is True:                 # the file says they asked not to be contacted
            try:
                fps, ignored = self._aliases(row.get("identifiers") or {})
            except Invalid as e:
                return {"outcome": "invalid", "reason": str(e)}
            if ignored:
                notes.append("not usable and left out: " + ", ".join(ignored))
            fps = self._with_others(fps, row)
            strong, weak = self._matches(c, fps)
            if len(strong) > 1:
                return {"outcome": "review", "reason": "these identifiers belong to two existing records",
                        "matches": [self._view(c, p, now) for p in sorted(strong)]}
            pid = next(iter(strong)) if strong else self._named(c, fps, weak, actor, now)
            if pid is None:
                pid = c.execute("INSERT INTO persons(created_at) VALUES (?)", (now,)).lastrowid
            new = not c.execute("SELECT dnc FROM persons WHERE id = ?", (pid,)).fetchone()["dnc"]
            # every key, the look-alike ones too, as `suppress` does: the +tag address and the name of somebody
            # who said stop must raise the question for the next person who claims them
            self._attach(c, pid, fps, now)
            if new:
                self._stop(c, actor, pid, now)
            else:
                c.execute("UPDATE aliases SET hint = NULL WHERE person_id = ?", (pid,))      # no hint of them, still
            return {"outcome": "do_not_contact", "person_id": pid, "recorded": new}
        try:
            owner = clean_owner(row.get("owner") or "")
            channel = _channel(row.get("channel"))
            fps, ignored = self._aliases(row.get("identifiers") or {}, strict=True)
            if ignored:                # only a name without an organisation gets this far
                notes.append("not usable and left out: " + ", ".join(ignored))
            fps = self._with_others(fps, row)
            reply = str(row.get("reply") or "").strip().lower().replace(" ", "_")
            if reply and reply not in REPLIES:
                raise Invalid(f"reply must be empty or one of {', '.join(REPLIES)}")
            at = now
            if row.get("sent_at"):
                try:
                    d = datetime.fromisoformat(str(row["sent_at"]).strip())
                    at = (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()
                except (OverflowError, OSError):        # the last day of year 9999 in a time zone behind UTC
                    at = -1
                if at > now + 86400:   # tomorrow can be a time zone; next year is a typing mistake
                    at = now
                    notes.append("the date is in the future; today's date is recorded instead")
                elif at <= 0:          # 0001-01-01 stands for "no date" in many exports, and no list could show it
                    at = now
                    notes.append("the date is not a believable one; today's date is recorded instead")
        except (Invalid, ValueError, TypeError, AttributeError, OverflowError, OSError) as e:
            reason = row.get("_reason") if isinstance(row.get("_reason"), str) else None
            return {"outcome": "invalid", "reason": reason or (str(e) if isinstance(e, (Invalid, ValueError))
                                                                else "this row has a field of the wrong kind")}
        strong, weak = self._matches(c, fps)
        if len(weak) > MAX_LOOKALIKES:
            return {"outcome": "invalid", "reason": _CROWD}
        if len(strong) > 1:
            return {"outcome": "review", "reason": "these identifiers belong to two existing records",
                    "matches": [self._view(c, p, now) for p in sorted(strong)]}
        pid = next(iter(strong)) if strong else None
        lookalikes = self._lookalikes(c, pid, weak, now)
        distinct = str(row.get("distinct") or "").strip().lower() in ("1", "yes", "true", "y")
        if row.get("same_as"):                     # a person reviewed this row and said which record it is
            try:
                target = self._resolve(c, int(row["same_as"]))
            except (TypeError, ValueError, OverflowError):      # not a number, or one no record could have
                target = None
            if target is None:
                return {"outcome": "invalid", "reason": "same_as names a record that doesn't exist"}
            if target != pid and target not in weak:
                return {"outcome": "invalid", "reason": f"same_as: record {target} is not a look-alike of this row, "
                                                        "so nothing was linked; check the number"}
            if pid is not None and pid != target:
                return {"outcome": "review", "matches": [self._view(c, pid, now), self._view(c, target, now)],
                        "reason": "same_as points at one record but an identifier here belongs to another; "
                                  "an import never merges records"}
            pid = target
        elif lookalikes:
            same_record = self._same_record(c, pid, fps, lookalikes, owner)
            held_by_me = same_record is not None and any(
                v["person_id"] == same_record and v["owner"] == owner and v["state"] != "free" for v in lookalikes)
            if same_record is not None and (not distinct or held_by_me):
                pid = same_record
            elif not distinct:
                risky = [v for v in lookalikes if v["state"] in _RISKY]
                if risky:
                    return {"outcome": "review", "matches": risky,
                            "reason": "looks like an existing record (same name and organisation, or the same "
                                      "address apart from a +tag) but nothing proves it. Add a same_as column "
                                      "with that record's number, or distinct=yes, and import again"}
        label = _line(row.get("label"), "label", 120) if isinstance(row.get("label"), str) else None
        new = pid is None
        if pid is None:
            pid = c.execute("INSERT INTO persons(label, created_at) VALUES (?, ?)", (label, at)).lastrowid
        if distinct:
            for v in lookalikes:
                if v["person_id"] != pid:
                    self._distinct(c, pid, v["person_id"], weak[v["person_id"]])
        v = self._view(c, pid, now)
        # Whatever becomes of the row, the record learns its identifiers, as it does from a refused claim: a later
        # claim by any of them finds it. Which ones this row added is noted, so the import can be taken back.
        first = self._top(c, "aliases")
        self._attach(c, pid, fps, now)
        wrote = {"person_id": pid, "made": new, "label_set": bool(new and label), "dnc": False, "before": None,
                 "hold": None, "touch": None, "reply": None, "alias_from": first, "alias_to": self._top(c, "aliases")}
        grew = wrote["alias_to"] > first
        if v["state"] == "do_not_contact":       # the block now covers this row's other identifiers too
            c.execute("UPDATE aliases SET hint = NULL WHERE person_id = ?", (pid,))
            journal.append(dict(wrote, dnc=True))
            return {"outcome": "do_not_contact", "person_id": pid}
        if v["state"] == "sent" and v["owner"] != owner:
            journal.append(wrote)
            return {"outcome": "conflict", "person_id": pid, "matches": [v],
                    "reason": f"{v['owner']} already contacted this person on {v['channel']}"}
        if v["state"] == "claimed" and v["owner"] != owner:
            # A message that went out outranks a claim that hasn't been used. The history takes the hold, and the
            # claimer is on record as the losing side of a double hold: their next claim or send is refused.
            self._event(c, now, actor, "double_hold", pid, kept=owner, lost=v["owner"], lost_state="claimed",
                        lost_channel=v["channel"])
            notes.append(f"{v['owner']} held an unused claim on this person; your earlier message takes it")
            v = dict(v, state="free")
        now_reply = v["reply"] if not reply else None if reply == "none" else reply
        wrote["reply"] = [v["reply"], now_reply]
        if now_reply != v["reply"]:
            grew = True
            c.execute("UPDATE persons SET reply = ? WHERE id = ?", (now_reply, pid))
        if v["state"] == "sent":
            journal.append(wrote)       # even unchanged: this file says so too, should an earlier import be taken back
            return {"outcome": "updated" if grew else "unchanged", "person_id": pid}
        outcome = "updated" if v["state"] == "claimed" else "imported"
        was = c.execute("SELECT * FROM holds WHERE person_id = ?", (pid,)).fetchone()
        c.execute("DELETE FROM holds WHERE person_id = ?", (pid,))
        c.execute("INSERT INTO holds(person_id, owner, channel, state, claimed_at, sent_at) VALUES (?,?,?,?,?,?)",
                  (pid, owner, channel, "sent", at, at))
        touch = c.execute("INSERT INTO touches(person_id, owner, channel, note, at) VALUES (?,?,?,?,?)",
                          (pid, owner, channel, f"imported by {actor}", at)).lastrowid
        if label and not new and v["label"] is None:
            wrote["label_set"] = True
        if label:
            c.execute("UPDATE persons SET label = COALESCE(label, ?) WHERE id = ?", (label, pid))
        journal.append(dict(wrote, before=dict(was) if was else None, touch=touch,
                            hold={"owner": owner, "channel": channel, "state": "sent", "claimed_at": at, "sent_at": at}))
        return {"outcome": outcome, "person_id": pid}

    # ---- reading

    def people(self, state: str | None = None, owner: str | None = None, q: str | None = None,
               limit: int = 200, reply: str | None = None) -> list[dict]:
        return self.page(state, owner, q, limit, reply)["people"]

    def page(self, state: str | None = None, owner: str | None = None, q: str | None = None, limit: int = 200,
             reply: str | None = None, offset: int = 0) -> dict:
        """One page of the list, latest first, and `total`: how many the filters let through.
        `reply` narrows to people already contacted: none (no reply yet), replied or signed_up."""
        q = _line(q, "q", 2000) or ""
        if len(q) > 200:
            raise Invalid("search for something shorter than 200 characters")
        if state is not None and (not isinstance(state, str) or state not in _STATE_SQL):
            raise Invalid("state must be one of " + ", ".join(_STATE_SQL))      # "contacted" is not one: "sent" is
        if owner is not None and not isinstance(owner, str):
            raise Invalid("owner must be a name")
        if reply is not None and (not isinstance(reply, str) or reply not in REPLIES):
            raise Invalid("reply must be one of " + ", ".join(REPLIES))
        try:
            offset = min(max(0, int(str(offset).strip())), 10 ** 9)
        except ValueError:
            raise Invalid("offset must be a whole number") from None
        where, args = ["p.merged_into IS NULL"], {"limit": max(1, min(_count(limit, "limit"), 1000)), "offset": offset}
        if state:
            where.append(_STATE_SQL[state])
        if owner:
            where.append("h.owner = :owner")
            args["owner"] = owner
        if reply:
            where.append(_STATE_SQL["sent"] + " AND COALESCE(p.reply, 'none') = :reply")
            args["reply"] = reply
        order = "COALESCE(h.sent_at, h.claimed_at, p.created_at) DESC, p.id DESC"
        if q:
            # an email address, profile link or handle typed into search finds the person by fingerprint
            # The same text is tried as each kind of identifier, the way somebody would type it from memory or from
            # the list's own hints: "in/asha-rao", "asha-rao", "@asha_builds", "asha_builds".
            low, bare = q.lower(), re.fullmatch(r"[A-Za-z0-9_%.-]{1,100}", q) is not None
            fps = []
            for tries in ({"email": q}, {"linkedin": q if "linkedin.com" in low else q.lstrip("/") if
                                         low.startswith(("in/", "/in/")) else "in/" + q if bare else ""},
                          {"x": q if q.startswith("@") or "x.com/" in low or "twitter.com/" in low else
                                "@" + q if bare else ""}):
                fps += [fingerprint(a, self.pepper) for a in identify(tries)[0]]
            marks = ", ".join(f":fp{i}" for i in range(len(fps)))
            args.update({f"fp{i}": fp for i, fp in enumerate(fps)})
            args["like"] = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(p.label LIKE :like ESCAPE '\\'"
                         + (f" OR p.id IN (SELECT person_id FROM aliases WHERE fp IN ({marks}))" if fps else "") + ")")
            order = "p.id DESC"
        with self._tx(write=False) as c:
            now = args["now"] = self.clock()
            chosen = "FROM persons p LEFT JOIN holds h ON h.person_id = p.id WHERE " + " AND ".join(where)
            total = c.execute("SELECT COUNT(*) n " + chosen, args).fetchone()["n"]
            ids = [r["id"] for r in c.execute(
                f"SELECT p.id {chosen} ORDER BY {order} LIMIT :limit OFFSET :offset", args)]
            return {"people": [self._view(c, pid, now) for pid in ids], "total": total}

    def stats(self, mine: str | None = None) -> dict:
        """The totals. With `mine`, also how many people that owner holds, counted as people(owner=...) lists them."""
        with self._tx(write=False) as c:
            now = self.clock()
            states = {"claimed": 0, "sent": 0, "do_not_contact": 0, "free": 0, "expired": 0}
            owners: dict[str, dict] = {}
            channels: dict[str, int] = {}
            replies = dict.fromkeys(REPLIES, 0)
            states["do_not_contact"] = c.execute(
                "SELECT COUNT(*) n FROM persons WHERE dnc = 1 AND merged_into IS NULL").fetchone()["n"]
            total = c.execute("SELECT COUNT(*) n FROM persons WHERE merged_into IS NULL").fetchone()["n"]
            for r in c.execute(
                    "SELECT h.owner, h.channel, p.reply, CASE WHEN h.state = 'sent' THEN 'sent' WHEN h.expires_at > ? "
                    "THEN 'claimed' END AS st, COUNT(*) n FROM holds h JOIN persons p ON p.id = h.person_id "
                    "WHERE p.dnc = 0 AND p.merged_into IS NULL GROUP BY h.owner, h.channel, p.reply, st", (now,)):
                st = r["st"]
                if not st:                    # a claim that ran out unused: anyone may claim the person again
                    states["expired"] += r["n"]
                    continue
                states[st] += r["n"]
                owners.setdefault(r["owner"], {"claimed": 0, "sent": 0})[st] += r["n"]
                if st == "sent":
                    replies[r["reply"] or "none"] += r["n"]
                    channels[r["channel"]] = channels.get(r["channel"], 0) + r["n"]
            states["free"] = total - sum(states.values())       # the five add up to `people`, as the list's tabs do
            double = c.execute("SELECT COUNT(*) n, COALESCE(MAX(id), 0) last FROM events WHERE action = 'double_hold'").fetchone()
            own = {} if mine is None else {"mine": c.execute(
                "SELECT COUNT(*) n FROM holds h JOIN persons p ON p.id = h.person_id WHERE p.merged_into IS NULL AND h.owner = ?",
                (mine,)).fetchone()["n"]}
            return {"people": total, "states": states, "owners": owners, "sent_by_channel": channels, "replies": replies,
                    "double_holds": double["n"], "double_last": double["last"], **own}

    def export(self):
        """Every record, oldest first, as rows for a spreadsheet: what a project's people can take away with them.
        It holds what the list holds, so no addresses: labels, masked hints, and who did what when. The rows come
        one at a time, so a list of any size is never all in memory; read them to the end without dawdling, since
        the database is held at one moment in time until then."""
        yield ["record", "label", "known by", "state", "held by", "channel", "claimed at", "claim ends", "sent at",
               "reply"]
        with self._tx(write=False) as c:
            now = self.clock()
            for r in c.execute(
                    "SELECT p.id, p.label, p.dnc, p.reply, h.owner, h.channel, h.state, h.claimed_at, h.expires_at, h.sent_at, "
                    "(SELECT GROUP_CONCAT(COALESCE(a.hint, a.kind), char(31)) FROM aliases a WHERE a.person_id = p.id "
                    "AND a.kind != 'email_loose') AS known FROM persons p LEFT JOIN holds h ON h.person_id = p.id "
                    "WHERE p.merged_into IS NULL ORDER BY p.id"):
                known = " | ".join(dict.fromkeys((r["known"] or "").split("\x1f"))).replace("name_org", "name")
                state = ("do_not_contact" if r["dnc"] else "free" if r["owner"] is None else "sent"
                         if r["state"] == "sent" else "claimed" if r["expires_at"] > now else "expired")
                yield [r["id"], r["label"] or "", known, state, r["owner"] or "", r["channel"] or "",
                       _iso(r["claimed_at"]) or "", (_iso(r["expires_at"]) if r["state"] == "claimed" else "") or "",
                       _iso(r["sent_at"]) or "", (r["reply"] or "none") if state == "sent" else ""]

    def events(self, limit: int = 50, action: str | None = None) -> list[dict]:
        """The latest events, newest first; `action` keeps one kind ("double_hold")."""
        limit = _count(limit, "limit")
        if action is not None and not (isinstance(action, str) and re.fullmatch(r"[a-z_:]{1,40}", action)):
            raise Invalid("action must be the name of a kind of event")
        with self._tx(write=False) as c:
            return [{"at": _iso(r["at"]), "actor": r["actor"], "action": r["action"], "person_id": r["person_id"],
                     "detail": json.loads(r["detail"]) if r["detail"] else None}
                    for r in c.execute("SELECT * FROM events WHERE (:action IS NULL OR action = :action) "
                                       "ORDER BY id DESC LIMIT :limit",
                                       {"action": action, "limit": max(1, min(limit, 500))})]

    def scrub(self, older_than_days: float) -> int:
        """Retention: erase labels and hints of people first seen more than N days ago. Fingerprints stay, so the
        no-second-knock rule keeps working without the registry knowing who anyone is."""
        cutoff = self.clock() - older_than_days * 86400
        old = "(SELECT id FROM persons WHERE created_at < ?)"
        with self._tx() as c:       # one statement each: person by person it held the write lock for minutes
            self._tidy(c, self.clock())
            n = c.execute("SELECT COUNT(*) n FROM persons WHERE created_at < ?", (cutoff,)).fetchone()["n"]
            c.execute("UPDATE persons SET label = NULL WHERE created_at < ? AND label IS NOT NULL", (cutoff,))
            c.execute(f"UPDATE aliases SET hint = NULL WHERE hint IS NOT NULL AND person_id IN {old}", (cutoff,))
            c.execute(f"UPDATE touches SET note = NULL WHERE note IS NOT NULL AND note NOT LIKE 'imported by %' "
                      f"AND person_id IN {old}", (cutoff,))
        self._settle()
        return n

    def forget(self, owner: str, name: str = "former member"):
        """Take a person who left the service out of the history. What they held stays held."""
        with self._tx() as c:
            c.execute("UPDATE holds SET owner = ? WHERE owner = ?", (name, owner))
            c.execute("UPDATE touches SET owner = ? WHERE owner = ?", (name, owner))
            c.execute("UPDATE touches SET note = ? WHERE note = ?", (f"imported by {name}", f"imported by {owner}"))
            c.execute("UPDATE events SET actor = ? WHERE actor = ?", (name, owner))
            # Their own imports can't be taken back by whoever is called that next; in other people's, a claim of
            # theirs that would be put back is put back under the new name.
            c.execute("DELETE FROM import_log WHERE import_id IN (SELECT id FROM imports WHERE actor = ?)", (owner,))
            c.execute("UPDATE imports SET actor = ?, closed = 1 WHERE actor = ?", (name, owner))
            for r in c.execute("SELECT rowid, before, hold FROM import_log WHERE before IS NOT NULL").fetchall():
                was = json.loads(r["before"])
                if was.get("owner") == owner:
                    c.execute("UPDATE import_log SET before = ? WHERE rowid = ?", (json.dumps(dict(was, owner=name)), r["rowid"]))
            c.execute("UPDATE events SET detail = REPLACE(detail, ?, ?) WHERE action = 'double_hold'",
                      (json.dumps(owner), json.dumps(name)))
        self._settle()

    # ---- operators (who may write, once the registry is shared)

    def add_operator(self, name: str) -> str:
        """Create an operator and return their token. It is shown once; only its SHA-256 is stored."""
        name = clean_owner(name)
        token = "ok_" + secrets.token_urlsafe(32)
        with self._tx() as c:
            if c.execute("SELECT 1 FROM operators WHERE name = ?", (name,)).fetchone():
                raise Invalid(f"operator {name!r} exists; remove it first to issue a new token")
            c.execute("INSERT INTO operators(name, token_sha256, created_at) VALUES (?,?,?)",
                      (name, hashlib.sha256(token.encode()).hexdigest(), self.clock()))
        return token

    def remove_operator(self, name: str) -> bool:
        with self._tx() as c:
            return c.execute("DELETE FROM operators WHERE name = ?", (name,)).rowcount > 0

    def operators(self) -> list[str]:
        with self._tx(write=False) as c:
            return [r["name"] for r in c.execute("SELECT name FROM operators ORDER BY name")]

    def authenticate(self, token: str) -> str | None:
        if not token:
            return None
        with self._tx(write=False) as c:
            r = c.execute("SELECT name FROM operators WHERE token_sha256 = ?",
                          (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
            return r["name"] if r else None
