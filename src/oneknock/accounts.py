"""Who may use a shared server: people who sign in by email, the projects they work in, and their agents' tokens.

- Signing in: an eight-digit code sent to the address, good for ten minutes, once, and five tries. No passwords.
  The code belongs to the browser that asked for it: nobody else's guesses count against it or can use it.
- A project is one registry in a database file of its own, so a mistake in a query can't show one team another's.
- A project's owner adds people by email. Being added is the invitation: that address can then sign in.
- An agent token belongs to one person in one project. It does outreach and nothing else.

By default only addresses somebody added may sign in. signup="open" lets any address in.
Codes, sessions and tokens are stored only as hashes.
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import re
import secrets
import sqlite3
import sys
import threading
from pathlib import Path
from urllib.parse import quote

from .registry import Gone, Invalid, Registry, Store, clean_owner, room, seal

CODE_MINUTES, CODE_TRIES, SESSION_DAYS = 10, 5, 30
CODES_PER_EMAIL, CODES_PER_IP, INVITES_PER_PERSON = 5, 30, 20        # per hour, per hour, per day
CODES_TO_ONE = 10       # an hour, to one mailbox, whoever asks: five from each network, but no more than this in all
CODES_IN_ALL = 300      # an hour, to addresses that are new here, so sign-ups can't be used to send mail in bulk
LOGIN_FAILS = 30        # wrong codes an hour from one visitor, whatever addresses they were for
CONSOLE = "console"     # who asked, for a code made on the server's own machine rather than by a browser
MAX_PROJECT_BYTES = 100 * 1024 * 1024       # about 100,000 people; hosted service only, so nobody can fill the disk
MAX_PROJECTS, MAX_TOKENS = 20, 20                                    # per person; per person and project
PLANS = {"free": (1, 3, 5), "team": (MAX_PROJECTS, 25, 50)}          # projects owned, people in each, people added
#                                                                      a day (each is an email); hosted service only
_EMAIL = re.compile(r"[a-z0-9][a-z0-9._%+'-]*@[a-z0-9-]+(\.[a-z0-9-]+)+")


def _mailbox(email: str) -> str:
    """The mailbox an address most likely belongs to: without its +tag and, at Gmail, without its dots. The number of
    codes sent goes by this. Counted by address, one mailbox could be sent five an hour for every tag somebody made up."""
    local, _, domain = email.partition("@")
    local = local.split("+", 1)[0] or local
    if domain in ("gmail.com", "googlemail.com"):
        local, domain = local.replace(".", "") or local, "gmail.com"
    return f"{local}@{domain}"


SCHEMA = """
CREATE TABLE IF NOT EXISTS users(email TEXT PRIMARY KEY, created_at REAL NOT NULL,
  plan TEXT NOT NULL DEFAULT 'free',
  invited INTEGER NOT NULL DEFAULT 0);             -- put in a project by somebody, and hasn't signed in yet
DROP TABLE IF EXISTS codes;
CREATE TABLE IF NOT EXISTS pending(email TEXT NOT NULL, asker TEXT NOT NULL, hash TEXT NOT NULL,
  expires_at REAL NOT NULL, tries INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (email, asker));
CREATE TABLE IF NOT EXISTS sessions(hash TEXT PRIMARY KEY, email TEXT NOT NULL, expires_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS members(project_id TEXT NOT NULL REFERENCES projects(id), email TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('owner', 'member')), added_at REAL NOT NULL, PRIMARY KEY (project_id, email));
CREATE INDEX IF NOT EXISTS members_email ON members(email);
CREATE TABLE IF NOT EXISTS tokens(id INTEGER PRIMARY KEY, hash TEXT NOT NULL UNIQUE, project_id TEXT NOT NULL,
  email TEXT NOT NULL, label TEXT, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS attempts(kind TEXT NOT NULL, who TEXT NOT NULL, at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS attempts_who ON attempts(kind, who, at);
CREATE INDEX IF NOT EXISTS attempts_at ON attempts(at);
"""


class Refused(Exception):
    """Not allowed, with the HTTP status that says so."""

    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def clean_email(raw) -> str:
    s = raw.strip().lower() if isinstance(raw, str) else ""
    if len(s) > 200 or not _EMAIL.fullmatch(s):
        raise Invalid("that doesn't look like an email address")
    return clean_owner(s)


def _text(raw, limit: int) -> str:
    """One line of plain text: it ends up in email subjects and on other people's screens."""
    return " ".join("".join(ch if ch.isprintable() else " " for ch in raw).split())[:limit].strip() if isinstance(raw, str) else ""


def _visitor(ip: str) -> str:
    """One IPv6 customer has a whole /64 to pick addresses from, so that is what gets counted."""
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return ip[:64]
    return str(ipaddress.ip_network((a, 64), strict=False)) if a.version == 6 and not a.ipv4_mapped else ip


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


class Accounts(Store):
    SCHEMA = SCHEMA
    COLUMNS = (("users", "plan", "ALTER TABLE users ADD COLUMN plan TEXT NOT NULL DEFAULT 'free'"),
               ("users", "invited", "ALTER TABLE users ADD COLUMN invited INTEGER NOT NULL DEFAULT 0"))

    def __init__(self, folder, pepper: str | None = None, signup: str = "invite", clock=None,
                 plans: bool = False, signups_per_hour: int | None = None, sealing: bool = True):
        if signup not in ("invite", "open"):
            raise Invalid("signup must be invite or open")
        self.folder, self.pepper, self.signup, self.plans = Path(folder), pepper or None, signup, plans
        self.signups_per_hour, self._said_full, self.paused_until = signups_per_hour, 0.0, 0.0
        self.sealing = sealing
        self.folder.mkdir(mode=0o700, parents=True, exist_ok=True)       # a new folder is ours alone
        (self.folder / "projects").mkdir(mode=0o700, exist_ok=True)
        super().__init__(self.folder / "accounts.db", **({"clock": clock} if clock else {}))
        self._open: dict[str, Registry] = {}
        self._lock = threading.Lock()
        self._code_key = (self.pepper or self._own_secret()).encode()

    def _own_secret(self) -> str:
        """What sign-in codes are hashed with on a server that has no pepper: a secret of its own, in a file beside
        the database and not inside it. A code is eight digits, so its bare hash could be worked out in minutes by
        anyone who got hold of the database file alone (a copy of it, a backup)."""
        path = self.folder / "codes.key"
        try:
            with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                f.write(secrets.token_hex(32))
        except FileExistsError:
            pass
        return path.read_text().strip() or "-"

    def _opened(self, c) -> None:
        """Every project's list is keyed by the pepper, so the wrong one is caught at the start. Which pepper is the
        right one is recorded by the server when it first starts, not by an upkeep command (`sealing=False`): one
        run by hand without the server's settings would otherwise record "none", and the server would then refuse
        its own folder."""
        if self.sealing or c.execute("SELECT 1 FROM meta WHERE key = 'pepper'").fetchone():
            seal(c, self.pepper)

    def _limit(self, c, kind: str, who: str, most: int, seconds: float, say: str | None = None):
        now = self.clock()
        c.execute("DELETE FROM attempts WHERE at < ?", (now - 86400,))
        c.execute("DELETE FROM pending WHERE expires_at < ?", (now,))      # a code nobody used goes with its ten minutes
        n = c.execute("SELECT COUNT(*) n FROM attempts WHERE kind = ? AND who = ? AND at > ?",
                      (kind, who, now - seconds)).fetchone()["n"]
        if n >= most:
            raise Refused(429, say or "too many requests; wait a while and try again")
        c.execute("INSERT INTO attempts VALUES (?,?,?)", (kind, who, now))

    # ---- people and signing in

    def add_user(self, email: str) -> str:
        email = clean_email(email)
        with self._tx() as c:
            self._add(c, email)
        return email

    def _add(self, c, email: str, invited: bool = False):
        c.execute("INSERT OR IGNORE INTO users(email, created_at, invited) VALUES (?,?,?)",
                  (email, self.clock(), int(invited)))
        if not invited:         # they signed in, or whoever runs the server added them
            c.execute("UPDATE users SET invited = 0 WHERE email = ? AND invited = 1", (email,))

    @staticmethod
    def _uninvite(c, emails):
        """Somebody who was put in a project and never signed in isn't kept once they are in none. It may have been a
        mistyped address, and a stranger's."""
        for email in emails:
            c.execute("DELETE FROM users WHERE email = ? AND invited = 1 AND NOT EXISTS (SELECT 1 FROM members "
                      "WHERE members.email = users.email)", (email,))

    def remove_user(self, email: str):
        """Everything about one person: the projects they own, their places in others, sessions and tokens."""
        email = clean_email(email)
        with self._tx() as c:           # their way in goes first, so that nothing new of theirs appears while the rest goes
            for table in ("tokens", "sessions", "pending", "users"):
                c.execute(f"DELETE FROM {table} WHERE email = ?", (email,))
        for p in self.projects(email):
            if p["role"] == "owner":
                self.delete_project(p, p["name"])
        with self._tx(write=False) as c:
            others = [r["id"] for r in c.execute("SELECT id FROM projects")]
        for pid in others:                  # every project, since they may have left some earlier
            try:
                self.registry({"id": pid}).forget(email)
            except Gone:                    # a list whose file is missing has nothing of theirs to take out
                pass
        with self._tx() as c:
            for table in ("members", "tokens", "sessions", "pending", "users"):
                c.execute(f"DELETE FROM {table} WHERE email = ?", (email,))
            for who in {email, _mailbox(email)}:        # as itself, and after a ">": asked for from here, invited to there
                c.execute("DELETE FROM attempts WHERE who = ? OR substr(who, -length(?)) = ?", (who, ">" + who, ">" + who))
        self._settle()

    def plan(self, email: str) -> str:
        with self._tx(write=False) as c:
            r = c.execute("SELECT plan FROM users WHERE email = ?", (email,)).fetchone()
            return r["plan"] if r and r["plan"] in PLANS else "free"

    def set_plan(self, email: str, plan: str):
        email = clean_email(email)
        if plan not in PLANS:
            raise Invalid("the plans are " + " and ".join(PLANS))
        with self._tx() as c:
            if not c.execute("UPDATE users SET plan = ? WHERE email = ?", (plan, email)).rowcount:
                raise Invalid("nobody with that address has signed in")

    def users(self) -> list[str]:
        with self._tx(write=False) as c:
            return [r["email"] for r in c.execute("SELECT email FROM users ORDER BY email")]

    def _code_hash(self, email: str, code: str) -> str:
        return hmac.new(self._code_key, f"code:{email}:{code}".encode(), hashlib.sha256).hexdigest()

    def known_mark(self, email: str) -> str:
        """What a browser that has signed in as `email` carries from then on. It names nobody to anyone who reads it,
        and only the server can make one."""
        return hmac.new(self._code_key, f"known:{email}".encode(), hashlib.sha256).hexdigest()

    def new_code(self, email: str, ip: str, asker: str = "", known: str = "") -> str | None:
        """A code to send to `email`, or None if none goes out (which the caller must not reveal).

        `asker` names the browser that asked (a hash of a cookie only it holds). The code works from that browser
        alone, and each browser has a code of its own: somebody else asking for a code for the same address neither
        replaces this one nor can use up its five tries.

        Each network has five codes an hour for one mailbox, so a stranger who asks and asks for somebody's address
        doesn't keep that person out; together they have CODES_TO_ONE, so nobody's inbox is flooded.

        `known` is the mark of a browser that has signed in before. One that carries the right mark for this address
        has an allowance of its own, which nobody else can use up, from however many networks they ask.

        asker="console" is the server's own machine (`oneknock user code`): no limits, since no email goes out, and
        a longer code that works in any browser and that wrong guesses can't use up."""
        email = clean_email(email)
        console = asker == CONSOLE
        with self._tx() as c:
            if not console:
                self._limit(c, "code-ip", _visitor(ip), CODES_PER_IP, 3600)
                full = ("too many codes were asked for this address in the last hour. Wait an hour, or ask whoever runs "
                        "the server for one")
                if known and hmac.compare_digest(known, self.known_mark(email)):
                    self._limit(c, "code-known", email, CODES_PER_EMAIL, 3600, full)
                else:
                    self._limit(c, "code-here", _visitor(ip) + ">" + _mailbox(email), CODES_PER_EMAIL, 3600, full)
                    self._limit(c, "code", _mailbox(email), CODES_TO_ONE, 3600, full)
            if not c.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
                if self.signup != "open":
                    return None
                most = self.signups_per_hour or CODES_IN_ALL
                try:        # members can sign in during a flood of sign-ups
                    self._limit(c, "code-all", "", most, 3600)
                except Refused:
                    # The answer stays the same as for anybody else, or it would say who has an account. The page
                    # learns from /api/health that sign-ups are paused, which is true for every visitor alike.
                    self.paused_until = self.clock() + 600
                    if self.clock() - self._said_full > 600:        # whoever runs the server hears of it, not of each
                        self._said_full = self.clock()
                        sys.stderr.write(f"oneknock: codes went to {most} new addresses in the last hour, so new "
                                         "sign-ups are paused for now; the limit is ONEKNOCK_SIGNUPS_PER_HOUR\n")
                    return None
            digits = 12 if console else 8
            code = f"{secrets.randbelow(10 ** digits):0{digits}d}"
            c.execute("INSERT OR REPLACE INTO pending VALUES (?,?,?,?,0)",
                      (email, asker, self._code_hash(email, code), self.clock() + CODE_MINUTES * 60))
        return " ".join(code[i:i + 4] for i in range(0, digits, 4))

    def sign_in(self, email: str, code, asker: str = "", ip: str = "") -> str | None:
        """A new session secret if the code is right, else None.

        An eight-digit code is tried only by the browser that asked for it (`asker`), five times at most. A
        twelve-digit one was made on the server's own machine: it works anywhere, and wrong guesses don't use it up,
        because there are too many to guess among. Either way a wrong try counts against the visitor who made it."""
        email = clean_email(email)
        code = re.sub(r"\s", "", code) if isinstance(code, str) else ""
        if not (len(code) in (8, 12) and code.isascii() and code.isdigit()):
            return None             # not something a code can be: never compared, whoever it was for
        mine = CONSOLE if len(code) == 12 else asker
        visitor = _visitor(ip) if ip else ""
        with self._tx() as c:
            now = self.clock()
            if visitor and c.execute("SELECT COUNT(*) n FROM attempts WHERE kind = 'login-fail' AND who = ? AND at > ?",
                                     (visitor, now - 3600)).fetchone()["n"] >= LOGIN_FAILS:
                raise Refused(429, "too many wrong codes from this network; wait an hour, then ask for a new code")
            r = c.execute("SELECT * FROM pending WHERE email = ? AND asker = ?", (email, mine)).fetchone()
            if not (r and r["expires_at"] >= now and hmac.compare_digest(r["hash"], self._code_hash(email, code))):
                if r and (r["expires_at"] < now or (mine != CONSOLE and r["tries"] + 1 >= CODE_TRIES)):
                    c.execute("DELETE FROM pending WHERE email = ? AND asker = ?", (email, mine))
                elif r and mine != CONSOLE:
                    c.execute("UPDATE pending SET tries = tries + 1 WHERE email = ? AND asker = ?", (email, mine))
                if visitor:
                    c.execute("INSERT INTO attempts VALUES ('login-fail', ?, ?)", (visitor, now))
                return None
            c.execute("DELETE FROM pending WHERE email = ? AND asker = ?", (email, mine))
            c.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
            self._add(c, email)
            secret = secrets.token_urlsafe(32)
            c.execute("INSERT INTO sessions VALUES (?,?,?)", (_hash(secret), email, now + SESSION_DAYS * 86400))
            return secret

    def session(self, secret: str) -> str | None:
        with self._tx(write=False) as c:
            r = c.execute("SELECT email FROM sessions WHERE hash = ? AND expires_at > ?",
                          (_hash(secret), self.clock())).fetchone()
            return r["email"] if r else None

    def sign_out(self, secret: str):
        with self._tx() as c:
            c.execute("DELETE FROM sessions WHERE hash = ?", (_hash(secret),))

    # ---- projects and who is in them

    def projects(self, email: str) -> list[dict]:
        with self._tx(write=False) as c:
            return [dict(r) for r in c.execute(
                "SELECT p.id, p.name, m.role, (SELECT o.email FROM members o WHERE o.project_id = p.id AND "
                "o.role = 'owner') AS owner FROM members m JOIN projects p ON p.id = m.project_id "
                "WHERE m.email = ? ORDER BY p.created_at, p.id", (email,))]

    def project(self, email: str, project_id: str) -> dict:
        """The project as `email` sees it. One you aren't in looks exactly like one that doesn't exist."""
        for p in self.projects(email):
            if p["id"] == project_id:
                return p
        raise Refused(404, "no such project, or you aren't in it")

    def registry(self, project: dict) -> Registry:
        """Pass a project that `project()` or `token()` returned: its id is never taken from the request.

        The list's file is made once, when the project is, and never again. A request can still be holding a project
        a moment after its owner deleted it, and a file can be lost in a bad restore: either way the answer is `Gone`,
        not a new empty list that says everybody is free."""
        return self._registry(project["id"], make=False)

    def _registry(self, project_id: str, make: bool) -> Registry:
        with self._lock:
            if project_id not in self._open:
                self._open[project_id] = Registry(self.folder / "projects" / f"{project_id}.db", pepper=self.pepper,
                                                  clock=self.clock, create=make,
                                                  max_bytes=MAX_PROJECT_BYTES if self.plans else None)
            return self._open[project_id]

    def new_project(self, email: str, name) -> dict:
        name = _text(name, 60)
        if not name:
            raise Invalid("give the project a name")
        plan = self.plan(email) if self.plans else None
        most = PLANS[plan][0] if plan else MAX_PROJECTS
        room(self.folder / "projects" / "x")        # each project is a new file: none on a disk that is nearly full
        with self._tx() as c:
            if not c.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
                raise Refused(401, "sign in first")         # removed from the server since this request began
            if c.execute("SELECT COUNT(*) n FROM members WHERE email = ? AND role = 'owner'",
                         (email,)).fetchone()["n"] >= most:
                if plan == "free":
                    raise Refused(402, "the free plan has one project; the Team plan has more")
                raise Refused(403, f"you already own {most} projects")
            pid, now = secrets.token_hex(8), self.clock()
            c.execute("INSERT INTO projects VALUES (?,?,?)", (pid, name, now))
            c.execute("INSERT INTO members VALUES (?,?,'owner',?)", (pid, email, now))
        self._registry(pid, make=True)
        return {"id": pid, "name": name, "role": "owner", "owner": email}

    def delete_project(self, project: dict, name, actor: str | None = None):
        """The project and its whole list, for good. The owner types the name, so it can't happen by a slip.
        `actor` is whoever asked: that they still own it is checked as part of the deletion itself."""
        if project["role"] != "owner":
            raise Refused(403, "only the project's owner can delete it")
        if name != project["name"]:
            raise Invalid("that isn't the project's name, so nothing was deleted")
        with self._lock:                # nothing can open, or make, this project's list while it is being removed
            with self._tx() as c:
                if actor is not None and self._role(c, project["id"], actor) != "owner":
                    raise Refused(403, "only the project's owner can delete it")
                people = [r["email"] for r in c.execute("SELECT email FROM members WHERE project_id = ?", (project["id"],))]
                for table, column in (("tokens", "project_id"), ("members", "project_id"), ("projects", "id")):
                    c.execute(f"DELETE FROM {table} WHERE {column} = ?", (project["id"],))
                self._uninvite(c, people)
            self._open.pop(project["id"], None)
            for end in ("", "-wal", "-shm"):
                (self.folder / "projects" / f"{project['id']}.db{end}").unlink(missing_ok=True)
        self._settle()

    def members(self, project: dict) -> list[dict]:
        with self._tx(write=False) as c:
            return [dict(r) for r in c.execute("SELECT email, role FROM members WHERE project_id = ? "
                                               "ORDER BY role DESC, added_at", (project["id"],))]

    @staticmethod
    def _role(c, project_id: str, email: str) -> str | None:
        r = c.execute("SELECT role FROM members WHERE project_id = ? AND email = ?", (project_id, email)).fetchone()
        return r["role"] if r else None

    def add_member(self, actor: str, project: dict, email) -> tuple[str, bool, bool]:
        """(the address, whether it was added just now, whether to send the invitation). Who may do it is read
        again inside the write: the project may have changed hands since the request began."""
        email = clean_email(email)
        if project["role"] != "owner":
            raise Refused(403, "only the project's owner can add people")
        plan = self.plan(actor) if self.plans else None
        with self._tx() as c:
            if self._role(c, project["id"], actor) != "owner":
                raise Refused(403, "only the project's owner can add people")
            if c.execute("SELECT 1 FROM members WHERE project_id = ? AND email = ?", (project["id"], email)).fetchone():
                return email, False, False
            n = c.execute("SELECT COUNT(*) n FROM members WHERE project_id = ?", (project["id"],)).fetchone()["n"]
            if plan and n >= PLANS[plan][1]:
                raise Refused(402, "the free plan has three people in a project; the Team plan has more" if plan == "free"
                              else f"a project can have {PLANS[plan][1]} people; write to us if you need more")
            most = PLANS[plan][2] if plan else INVITES_PER_PERSON
            self._limit(c, "invite", actor, most, 86400, f"you can add {most} people a day; add the rest tomorrow")
            now = self.clock()
            self._add(c, email, invited=True)
            c.execute("INSERT INTO members VALUES (?,?,'member',?)", (project["id"], email, now))
            # one invitation a day to an address from a project: adding, removing and adding again sends no more
            told = project["id"] + ">" + email
            invite = not c.execute("SELECT 1 FROM attempts WHERE kind = 'invited' AND who = ? AND at > ?",
                                   (told, now - 86400)).fetchone()
            if invite:
                c.execute("INSERT INTO attempts VALUES ('invited', ?, ?)", (told, now))
        return email, True, invite

    def remove_member(self, actor: str, project: dict, email):
        """The owner removes somebody, or a member leaves. Their tokens for the project stop working at once."""
        email = clean_email(email)
        if project["role"] != "owner" and email != actor:
            raise Refused(403, "only the project's owner can remove people")
        if project["role"] == "owner" and email == actor:
            raise Invalid("a project needs its owner, so you can't leave this one")
        with self._tx() as c:
            # As things stand now, not as they stood when the request began: a project handed over a moment ago
            # must not lose its new owner to the old one's "remove", or to the new owner's own "leave".
            mine, theirs = self._role(c, project["id"], actor), self._role(c, project["id"], email)
            if theirs is None or mine is None:
                raise Refused(404, "that person isn't in this project")
            if theirs == "owner":
                raise Invalid("a project needs its owner, so you can't leave this one" if email == actor else
                              "a project needs its owner; they can make somebody else the owner and then leave")
            if email != actor and mine != "owner":
                raise Refused(403, "only the project's owner can remove people")
            c.execute("DELETE FROM tokens WHERE project_id = ? AND email = ?", (project["id"], email))
            c.execute("DELETE FROM members WHERE project_id = ? AND email = ?", (project["id"], email))
            self._uninvite(c, [email])

    def hand_over(self, actor: str, project: dict, email) -> str:
        """The owner makes somebody already in the project its owner, and stays in it as a member. A project whose
        only owner has moved on can otherwise never add or remove anybody again."""
        email = clean_email(email)
        if project["role"] != "owner":
            raise Refused(403, "only the project's owner can hand it over")
        if email == actor:
            raise Invalid("you already own this project")
        with self._tx() as c:
            if not c.execute("SELECT 1 FROM members WHERE project_id = ? AND email = ? AND role = 'owner'",
                             (project["id"], actor)).fetchone():       # handed over since this request began
                raise Refused(403, "only the project's owner can hand it over")
            if not c.execute("SELECT 1 FROM members WHERE project_id = ? AND email = ?", (project["id"], email)).fetchone():
                raise Refused(404, "that person isn't in this project; add them first")
            if self.plans:              # what a project may hold follows its owner's plan
                r = c.execute("SELECT plan FROM users WHERE email = ?", (email,)).fetchone()
                projects, people, _ = PLANS[r["plan"] if r and r["plan"] in PLANS else "free"]
                owned = c.execute("SELECT COUNT(*) n FROM members WHERE email = ? AND role = 'owner'", (email,)).fetchone()["n"]
                here = c.execute("SELECT COUNT(*) n FROM members WHERE project_id = ?", (project["id"],)).fetchone()["n"]
                if owned >= projects or here > people:     # said without numbers: which plan somebody is on is theirs to tell
                    raise Refused(402, "their plan doesn't have room for this project")
            self._own(c, project["id"], email)
        return email

    @staticmethod
    def _own(c, project_id: str, email: str):
        c.execute("UPDATE members SET role = 'member' WHERE project_id = ? AND role = 'owner'", (project_id,))
        c.execute("UPDATE members SET role = 'owner' WHERE project_id = ? AND email = ?", (project_id, email))

    def set_owner(self, project_id: str, email) -> str:
        """For whoever runs the server: give a project to an address, when its owner can no longer sign in."""
        email = clean_email(email)
        with self._tx() as c:
            if not c.execute("SELECT 1 FROM projects WHERE id = ?", (project_id,)).fetchone():
                raise Invalid("there is no project with that id; see them with: oneknock project list")
            self._add(c, email)
            c.execute("INSERT OR IGNORE INTO members VALUES (?,?,'member',?)", (project_id, email, self.clock()))
            self._own(c, project_id, email)
        return email

    def adopt(self, source, owner, name=None, renames: dict | None = None, apply: bool = False) -> dict:
        """For whoever runs the server: bring a registry from before sign-in in as a project.

        Such a registry is one list held under operator names ("alice"). Started with --accounts, the server never
        opens it again: everybody in it reads as free in the new projects, and whoever said stop is forgotten. This
        copies the list into a project of its own, owned by `owner`, and hands each operator's claims and messages
        to the address in `renames` ({"alice": "alice@example.org"}), who is added to the project. A name left out
        stays as it is: still held, by somebody who cannot sign in.

        The old file is read, never changed. Without `apply` nothing is kept: the answer says what would happen.
        The pepper must be the one the list was made with, or nobody in it would match."""
        owner = clean_email(owner)
        name = _text(name, 60) or "Imported list"
        renames = {clean_owner(old): clean_email(new) for old, new in (renames or {}).items()}
        with self._tx(write=False) as c:
            if not c.execute("SELECT 1 FROM meta WHERE key = 'pepper'").fetchone():
                raise Invalid("start the server on this folder once first: until then it isn't recorded which "
                              "ONEKNOCK_PEPPER this server uses, and a list adopted with another would match nobody")
        pid = secrets.token_hex(8)
        dest = self.folder / "projects" / f"{pid}.db"

        def discard():
            for end in ("", "-wal", "-shm"):
                Path(f"{dest}{end}").unlink(missing_ok=True)
        try:
            # SQLite's own copy: consistent even while a server still has the old file open, and read-only
            old = sqlite3.connect("file:" + quote(os.path.abspath(source)) + "?mode=ro", uri=True)
            try:
                if not old.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'persons'").fetchone():
                    raise sqlite3.DatabaseError("it holds no list of people")
                new = sqlite3.connect(dest)
                try:
                    old.backup(new)
                finally:
                    new.close()
            finally:
                old.close()
            os.chmod(dest, 0o600)
            reg = Registry(dest, pepper=self.pepper, clock=self.clock, create=False)      # refuses another pepper
            held = {who: n["claimed"] + n["sent"] for who, n in reg.stats()["owners"].items()}
            people = reg.stats()["people"]
            if apply:
                for operator in reg.operators():        # the old tokens open nothing here
                    reg.remove_operator(operator)
                for was, now in renames.items():
                    reg.forget(was, now)
        except sqlite3.Error as e:
            discard()
            raise Invalid(f"{source} can't be read as a OneKnock registry ({e})") from None
        except BaseException:
            discard()
            raise
        out = {"id": pid, "name": name, "owner": owner, "people": people,
               "operators": [{"name": who, "holds": n, "becomes": renames.get(who)} for who, n in sorted(held.items())]}
        if not apply:
            discard()
            return {**out, "applied": False}
        with self._tx() as c:
            at = self.clock()
            c.execute("INSERT INTO projects VALUES (?,?,?)", (pid, name, at))
            for email in dict.fromkeys([owner, *renames.values()]):
                self._add(c, email)
                c.execute("INSERT INTO members VALUES (?,?,?,?)", (pid, email, "owner" if email == owner else "member", at))
        return {**out, "applied": True}

    def overview(self) -> list[dict]:
        """Every project, for whoever runs the server: its id, name, owner and how many people are in it."""
        with self._tx(write=False) as c:
            return [dict(r) for r in c.execute(
                "SELECT p.id, p.name, (SELECT o.email FROM members o WHERE o.project_id = p.id AND o.role = 'owner') "
                "AS owner, (SELECT COUNT(*) FROM members m WHERE m.project_id = p.id) AS people FROM projects p "
                "ORDER BY p.created_at, p.id")]

    # ---- agent tokens

    def new_token(self, email: str, project: dict, label) -> dict:
        token = "ok_" + secrets.token_urlsafe(32)
        label = _text(label, 60) or "Agent"
        with self._tx() as c:
            if not c.execute("SELECT 1 FROM members WHERE project_id = ? AND email = ?",
                             (project["id"], email)).fetchone():       # removed since this request began
                raise Refused(404, "no such project, or you aren't in it")
            if c.execute("SELECT COUNT(*) n FROM tokens WHERE email = ? AND project_id = ?",
                         (email, project["id"])).fetchone()["n"] >= MAX_TOKENS:
                raise Refused(403, f"you already have {MAX_TOKENS} tokens in this project; revoke one first")
            tid = c.execute("INSERT INTO tokens(hash, project_id, email, label, created_at) VALUES (?,?,?,?,?)",
                            (_hash(token), project["id"], email, label, self.clock())).lastrowid
        return {"id": tid, "label": label, "token": token}

    def tokens(self, email: str, project: dict) -> list[dict]:
        with self._tx(write=False) as c:
            return [dict(r) for r in c.execute("SELECT id, label, created_at FROM tokens WHERE email = ? AND "
                                               "project_id = ? ORDER BY id", (email, project["id"]))]

    def revoke_token(self, email: str, project: dict, token_id):
        with self._tx() as c:
            if type(token_id) is not int or not 0 < token_id < 2 ** 62 or not c.execute(
                    "DELETE FROM tokens WHERE id = ? AND email = ? AND project_id = ?",
                    (token_id, email, project["id"])).rowcount:
                raise Refused(404, "no such token")

    def token(self, token: str) -> tuple[str, dict] | None:
        """(who, which project) for an agent token, if that person is still in the project."""
        with self._tx(write=False) as c:
            r = c.execute("SELECT t.email, p.id, p.name, m.role FROM tokens t JOIN projects p ON p.id = t.project_id "
                          "JOIN members m ON m.project_id = t.project_id AND m.email = t.email WHERE t.hash = ?",
                          (_hash(token),)).fetchone()
            return (r["email"], {"id": r["id"], "name": r["name"], "role": r["role"]}) if r else None

    def here(self, project: dict) -> bool:
        """Whether a project a request started with still exists."""
        with self._tx(write=False) as c:
            return c.execute("SELECT 1 FROM projects WHERE id = ?", (project["id"],)).fetchone() is not None
