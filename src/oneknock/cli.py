"""oneknock: the command line.

  oneknock serve                              run the registry server (the one source of truth)
  oneknock check --email a@example.org              is this person free?
  oneknock claim --email a@example.org --channel email [--label "..."]
  oneknock sent 12            |  oneknock sent --email a@example.org
  oneknock release 12         |  oneknock stop --email a@example.org     (do not contact)
  oneknock list [--mine] [--state sent] [--q text]
  oneknock stats
  oneknock import history.csv --channel email --owner alice         (a preview; add --apply to write)
  oneknock undo-import                        your imports of the last hour; add a number to take that one back
  oneknock export --out list.csv              the whole list as a spreadsheet file
  oneknock serve --accounts DIR               the same, with email sign-in and projects
  oneknock user add EMAIL --accounts DIR      let somebody sign in (on the server's machine)
  oneknock project list --accounts DIR        every project, its owner and how many people are in it
  oneknock project owner ID EMAIL --accounts DIR     give a project to somebody, when its owner can't sign in
  oneknock project adopt OLD.db --accounts DIR --owner EMAIL --as alice=alice@example.org
                                              bring a list from before sign-in in as a project (a preview; --apply)
  oneknock operator add NAME | remove NAME | list                  (on the server's machine, without email sign-in)

Everything except `serve`, `user`, `project`, `operator` and `scrub` talks to the server at ONEKNOCK_URL; see client.py.
Exit status: 0 go ahead; 2 don't contact (taken, already contacted, possible match, do not contact); 3 you already
hold this person and no message is recorded (a run that stopped between its claim and its sent ends up here: find out
whether the message went before sending again); 1 something is wrong, a mistyped command included. An import ends
with 1 when rows were left out that a person has to look at.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sqlite3
import sys
import threading
from pathlib import Path

from . import __version__
from .client import Client, ClientError
from .identity import CHANNELS, REPLIES

GO = {"granted", "recorded", "released", "suppressed", "free"}
HELD = {"already_yours", "yours"}         # yours, unsent: not a refusal, and not a fresh go-ahead either


class _Parser(argparse.ArgumentParser):
    """A mistyped command ends with 1. argparse's own 2 would read as "don't contact", and a script that skips
    people on 2 would skip everybody without a word."""

    def error(self, message):
        self.print_usage(sys.stderr)
        self.exit(1, f"{self.prog}: {message}\n")


def _safe(text: str) -> str:
    """Text from the registry, fit for a terminal. A label is whatever somebody typed or imported, and an escape
    sequence in one could repaint the screen or hide a line."""
    return "".join(ch if ch == "\n" or ch.isprintable() else "?" for ch in text)


def _out(text: str = "") -> None:
    print(_safe(text))


def _ids(a) -> dict:
    return {k: getattr(a, k, None) or "" for k in ("email", "linkedin", "x", "name", "org")}


def _add_ids(p):
    p.add_argument("--email")
    p.add_argument("--linkedin", help="profile URL or the part after /in/")
    p.add_argument("--x", help="handle or profile URL")
    p.add_argument("--name", help="full name (only used together with --org)")
    p.add_argument("--org", help="organisation")


def _line(v: dict) -> str:
    who = v.get("label") or ", ".join(k["hint"] or k["kind"] for k in v.get("known_by", [])) or "(no label)"
    bits = [f"#{v['person_id']}", v["state"].replace("_", " ")]
    if v.get("owner") and v["state"] in ("claimed", "sent"):
        bits.append(f"by {v['owner']} on {v['channel']}")
    if v.get("sent_at"):
        bits.append(f"sent {v['sent_at'][:10]}" + (f", {v['reply'].replace('_', ' ')}" if v.get("reply") else ""))
    elif v.get("expires_at"):
        bits.append(f"until {v['expires_at'][:16].replace('T', ' ')} UTC")
    return "  ".join(bits) + "  " + who


def _show(out: dict, as_json: bool) -> int:
    word = out.get("outcome") or out.get("verdict")
    if as_json:
        print(json.dumps(out, indent=2))
    else:
        _out(word.replace("_", " ").upper())
        if out.get("person"):
            _out("  " + _line(out["person"]))
        for m in out.get("matches") or []:
            _out(f"  {m.get('match', 'match')}: " + _line(m))
        if out.get("ignored"):
            _out("  ignored (not usable): " + ", ".join(out["ignored"]))
        for d in out.get("double_hold") or []:
            _out(f"  DOUBLE HOLD: before the registry learned these were one person, {d.get('kept')} and "
                 f"{d.get('lost')} had both been told yes ({d.get('lost')} had "
                 f"{'contacted' if d.get('lost_state') == 'sent' else 'claimed'} them). Talk before either of you writes.")
        if isinstance(out.get("lapsed"), dict):
            _out(f"  NOTE: {out['lapsed'].get('owner')} held this person before you and the claim ran out with no "
                 "message recorded. If one may have gone anyway, ask them before you write.")
        if word == "possible_match":
            print("  Nothing was reserved. If it is the same person: --same-as <number>. If not: --different-person.")
        if word in HELD:
            print("  You already hold this person and no message is recorded. If one may have gone out, check before "
                  "sending again; once it is out, run: oneknock sent")
    return 0 if word in GO else 3 if word in HELD else 2


def _serve(a) -> int:
    from .registry import Registry
    from .server import make_server
    env = os.environ.get
    reg = acc = mailer = None
    if a.accounts and (a.shared or a.host not in ("127.0.0.1", "localhost", "::1")) and not env("ONEKNOCK_PEPPER"):
        if not (Path(a.accounts) / "accounts.db").exists():
            raise SystemExit("Set ONEKNOCK_PEPPER (a long random value, kept only on this machine and in one safe "
                             "copy) before the first start. It keys every fingerprint in the lists, so that a copy "
                             "of a file is no use to anyone who finds it.")
        # Lists are already here, made without one. Refusing to start would push whoever runs this into adding a
        # pepper, and with a new pepper nobody in those lists would match any more.
        print("oneknock: WARNING: this server's lists were made without ONEKNOCK_PEPPER, so the fingerprints in its "
              "files are not keyed. It keeps working. Do NOT add a pepper now: every list already here would stop "
              "matching anybody (everybody free, every \"stop\" forgotten).", file=sys.stderr, flush=True)
    made = not a.accounts and not os.path.exists(a.db)
    if a.accounts:
        acc = _accounts(a, sealing=True)
        if env("ONEKNOCK_SMTP_URL"):
            from .mail import smtp_mailer
            mailer = smtp_mailer(env("ONEKNOCK_SMTP_URL"), env("ONEKNOCK_MAIL_FROM") or "")
            threading.Thread(target=_mail_check, args=(mailer,), daemon=True).start()
        for old in sorted(Path(a.accounts).glob("*.db")):          # a registry from before email sign-in
            n = _people_in(old) if old.name != "accounts.db" else 0
            if n:
                print(f"oneknock: WARNING: {old} holds {n} people from before email sign-in and is NOT used by this "
                      "server. In the projects here those people read as free, and anyone in it who said stop is "
                      f"forgotten. Bring it in as a project: oneknock project adopt {old} --accounts {a.accounts} "
                      "--owner EMAIL (see \"Moving from operator tokens\" in docs/shared-deployment.md).",
                      file=sys.stderr, flush=True)
    else:
        try:
            reg = Registry(a.db, pepper=env("ONEKNOCK_PEPPER"))
        except sqlite3.Error as e:
            raise ValueError(f"can't open or make the registry at {os.path.abspath(a.db)} ({e}). Check that its "
                             "folder exists and can be written to") from None
    if not 0 <= a.port <= 65535:
        raise ValueError("--port must be between 0 and 65535")
    httpd = make_server(reg, a.host, a.port, behind_tls=a.behind_tls, verbose=a.verbose, shared=a.shared,
                        accounts=acc, mailer=mailer, public_url=env("ONEKNOCK_PUBLIC_URL"), hosted=_on("ONEKNOCK_HOSTED"),
                        repo=env("ONEKNOCK_REPO_URL"), connections=max(16, min(512, (_files() - 64) // 6)))
    mode = ("email sign-in" + ("" if mailer else ", codes are printed here") if acc else
            "shared: tokens required, always" if httpd.shared else
            "tokens required" if reg.operators() else "open mode: this machine only, no tokens")
    here = f"http://{a.host}:{httpd.server_address[1]}"
    where = f"{httpd.app_url} (listening on {here})" if env("ONEKNOCK_PUBLIC_URL") else here
    # The whole path, and whether the registry is new. Started from another folder, a server used to make an empty
    # ./oneknock.db there without a word, and everybody already contacted read as free.
    print(f"OneKnock {__version__} at {where}  ({mode})  db: {os.path.abspath(a.accounts or a.db)}"
          + ("  (a NEW, empty registry, made just now)" if made else ""), flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


def _files() -> int:
    """How many files this process may have open, raised as far as it is allowed to. Every connection is one, and a
    request opens the database beside it: a server that takes more connections than it has files answers them with
    errors."""
    try:
        import resource
    except ImportError:                 # not on this system
        return 1024
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    for want in (16384, 8192, 4096, 2048):
        if soft >= want:
            break
        if hard == resource.RLIM_INFINITY or hard >= want:
            try:
                resource.setrlimit(resource.RLIMIT_NOFILE, (want, hard))
                soft = want
                break
            except (ValueError, OSError):       # the system's own ceiling is lower than what it reports
                continue
    return soft if soft != resource.RLIM_INFINITY else 16384


def _load_env(path: str) -> None:
    """Take the server's settings from its environment file, as systemd reads it: KEY=value lines, quotes around a
    value dropped, # and ; for comments. Upkeep commands need the same pepper the server has."""
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line[0] in "#;" or "=" not in line:
                continue
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            if key.startswith("ONEKNOCK_"):
                os.environ[key] = value


def _as_owner(path: str) -> None:
    """Started as root, carry on as whoever owns the data. A file made by root in the server's folder shuts the
    server out of its own database."""
    if not hasattr(os, "geteuid") or os.geteuid() != 0:
        return
    p = Path(path).resolve()
    while not p.exists() and p != p.parent:
        p = p.parent
    owner = p.stat()
    if owner.st_uid:
        os.setgroups([])
        os.setgid(owner.st_gid)
        os.setuid(owner.st_uid)


def _mail_check(mailer) -> None:
    """Sign in to the mail server once at the start, so a wrong password shows here and not as silence later."""
    try:
        mailer.check()
    except Exception as e:   # noqa: BLE001
        print(f"oneknock: WARNING: can't sign in to the mail server ({_why(e)}). Nobody will get a sign-in code or an "
              "invitation until this is fixed. `oneknock user code EMAIL --accounts DIR` prints a code here meanwhile.",
              file=sys.stderr, flush=True)


def _why(e: Exception) -> str:
    """What went wrong with the mail server, without the address or the password an error text can carry."""
    code = getattr(e, "smtp_code", None)
    return type(e).__name__ + (f" {code}" if code else f": {e.strerror}" if getattr(e, "strerror", None) else "")


def _people_in(path) -> int:
    """How many people a registry file holds; 0 for a file that isn't one. Opens it read-only."""
    try:
        c = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
        try:
            return c.execute("SELECT COUNT(*) FROM persons").fetchone()[0]
        finally:
            c.close()
    except sqlite3.Error:
        return 0


def _is_registry(path) -> bool:
    try:
        c = sqlite3.connect(f"file:{Path(path).resolve()}?mode=ro", uri=True)
        try:
            return c.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'persons'").fetchone() is not None
        finally:
            c.close()
    except sqlite3.Error:
        return False


def _existing_registry(path: str, hint: str = "") -> str:
    """Upkeep commands work on a registry that is already there. Opening a mistyped path used to make a new empty
    one and report success on it."""
    if not os.path.exists(path):
        raise ValueError(f"there is no registry at {path}" + hint)
    if not _is_registry(path):
        raise ValueError(f"{path} is not a OneKnock registry")
    return path


def _accounts(a, new: bool = True, sealing: bool = False):
    from .accounts import Accounts
    if not new and not (Path(a.accounts) / "accounts.db").exists():
        raise ValueError(f"there is no server with email sign-in in {a.accounts}")
    cap = (os.environ.get("ONEKNOCK_SIGNUPS_PER_HOUR") or "").strip()
    if cap and (not cap.isascii() or not cap.isdecimal() or not int(cap)):
        raise SystemExit("ONEKNOCK_SIGNUPS_PER_HOUR must be a whole number above 0")
    return Accounts(a.accounts, pepper=os.environ.get("ONEKNOCK_PEPPER"), signups_per_hour=int(cap) if cap else None,
                    signup=os.environ.get("ONEKNOCK_SIGNUP") or "invite", plans=_on("ONEKNOCK_HOSTED"), sealing=sealing)


def _on(name: str) -> bool:
    """A switch in the environment. "0" and "false" are off: taken as on, they once turned the hosted site and its
    plans on for a private server."""
    value = (os.environ.get(name) or "").strip().lower()
    if value in ("", "0", "false", "no", "off"):
        return False
    if value in ("1", "true", "yes", "on"):
        return True
    raise SystemExit(f"{name} must be 1 or 0, not {value!r}")


def _user(a) -> int:
    acc = _accounts(a, new=a.action == "add")
    if a.action == "code":
        from .accounts import CONSOLE
        code = acc.new_code(a.email or "", "", CONSOLE)     # made here: no limit, and it works in whichever browser
        if not code:
            print(f"oneknock: {a.email} may not sign in here; add them first (oneknock user add)", file=sys.stderr)
            return 1
        print(f"A sign-in code for {a.email}, good once and for ten minutes:\n\n  {code}\n\n"
              "Anyone who has it can sign in as them. Pass it on privately.")
        return 0
    if a.action == "plan":
        acc.set_plan(a.email or "", a.plan)
        print(f"{a.email} is on the {a.plan} plan")
        return 0
    if a.action == "remove":
        from .accounts import clean_email
        email = clean_email(a.email or "")
        if email not in acc.users() and not acc.projects(email):       # (a removal that was cut short left the second)
            print(f"oneknock: nobody with the address {email} is here; nothing was removed", file=sys.stderr)
            return 1
        owned = [p["name"] for p in acc.projects(email) if p["role"] == "owner"]
        others = sum(1 for p in acc.projects(email) if p["role"] != "owner")
        if not a.yes:
            print(f"This would erase {email}: their sign-in, their agents' tokens and their place in {others} other "
                  f"project(s).\nIt would also delete, for good, the {len(owned)} project(s) they own and those "
                  "projects' lists" + (": " + ", ".join(owned) if owned else "") + ".\n"
                  "Nothing has been removed. Run the same command with --yes to go ahead.")
            return 1
        acc.remove_user(email)
        print(f"{email} is gone, with the {len(owned)} project(s) they owned")
        return 0
    print(f"{acc.add_user(a.email or '')} can sign in" if a.action == "add" else "\n".join(acc.users()) or "(nobody yet)")
    return 0


def _project(a) -> int:
    acc = _accounts(a, new=False)
    if a.action == "adopt":
        return _adopt(a, acc)
    if a.action == "owner":
        if not a.id or not a.email:
            raise ValueError("give the project's id and the new owner's address: oneknock project owner ID EMAIL")
        was = next((p["owner"] for p in acc.overview() if p["id"] == a.id), None)
        email = acc.set_owner(a.id, a.email)
        print(f"{email} now owns project {a.id}" + (f"; {was} stays in it as a member" if was and was != email else ""))
        return 0
    rows = acc.overview()
    for p in rows:
        _out(f"{p['id']}  {p['people']:>3} people  owner {p['owner'] or '(nobody)'}  {p['name']}")
    if not rows:
        print("(no projects yet)")
    return 0


def _adopt(a, acc) -> int:
    if not a.id or not a.owner:
        raise ValueError("give the old registry's file and who will own the project: "
                         "oneknock project adopt OLD.db --accounts DIR --owner EMAIL")
    source = _existing_registry(a.id)
    renames = {}
    for pair in a.as_ or []:
        was, eq, now = pair.partition("=")
        if not eq or not was.strip() or not now.strip():
            raise ValueError(f"--as takes OPERATOR=EMAIL, for example --as alice=alice@example.org (got {pair!r})")
        renames[was.strip()] = now.strip()
    out = acc.adopt(source, a.owner, a.name, renames, apply=a.apply)
    known = {o["name"] for o in out["operators"]}
    strangers = sorted(set(renames) - known)
    _out(("ADOPTED" if out["applied"] else "PREVIEW (nothing written; add --apply to do it)") + f": {source}")
    _out(f"  {out['people']} people go into the project \"{out['name']}\", owned by {out['owner']}"
         + (f" (project {out['id']})" if out["applied"] else ""))
    for o in out["operators"]:
        _out(f"  {o['name']}: {o['holds']} claimed or contacted, " + (
            f"handed to {o['becomes']}, who is added to the project" if o["becomes"] else
            f"NOT handed to anybody: they stay held by \"{o['name']}\", who can't sign in. Add --as {o['name']}=EMAIL"))
    for name in strangers:
        _out(f"  {name}: holds nobody in this list (check the spelling: names are matched exactly)")
    if out["applied"]:
        _out("The old file was not changed. Stop the server that used it, so nobody claims there by mistake.")
    return 0


def _operator(a) -> int:
    from .registry import Registry
    made = not os.path.exists(a.db)
    if made and a.action != "add":
        raise ValueError(f"there is no registry at {a.db}; give its path with --db")
    if not made:
        _existing_registry(a.db)
    reg = Registry(a.db, check_pepper=False)       # names and tokens only: no fingerprint is read or written here
    if a.action == "add":
        token = reg.add_operator(a.name)
        print(f"Operator {a.name} added to {os.path.abspath(a.db)}" + (" (a new registry, made just now)" if made else "")
              + f". Their token, shown this once (only its hash is stored):\n\n  {token}\n\n"
              "Give it to them privately. From now on the server requires a token on every call.")
    elif a.action == "remove":
        if not reg.remove_operator(a.name):
            print(f"oneknock: there is no operator named {a.name}; nothing was removed", file=sys.stderr)
            return 1
        print(f"removed {a.name}: their token no longer works")
    else:
        print("\n".join(reg.operators()) or "(none: the server runs in open mode, this machine only)")
    return 0


def _scrub(a) -> int:
    from .registry import Registry
    if not 0 <= a.days < 1e6:           # not a negative number, and not "nan" or "inf", which float() accepts
        raise ValueError("--days must be 0 or more")
    if a.accounts:
        _accounts(a, new=False)
        files = sorted((Path(a.accounts) / "projects").glob("*.db"))
    else:
        files = [Path(_existing_registry(a.db, "; give --db FILE, or --accounts DIR for a server with email sign-in"))]
    total = sum(Registry(_existing_registry(str(f)), check_pepper=False).scrub(a.days) for f in files)
    print(f"scrubbed {total} records" + (f" in {len(files)} project(s)" if a.accounts else ""))
    return 0


CHUNK = 5000                # the most rows the server takes in one request
CHUNK_BYTES = 1_500_000     # and the most text: the server stops reading a request at 2 MiB


def _parts(rows: list[dict]):
    """(where it starts, its rows), each small enough for one request by count and by size."""
    start, size = 0, 0
    for i, row in enumerate(rows):
        n = len(json.dumps(row)) + 2
        if i > start and (i - start >= CHUNK or size + n > CHUNK_BYTES):
            yield start, rows[start:i]
            start, size = i, 0
        size += n
    if rows:
        yield start, rows[start:]


def _import(a, client: Client) -> int:
    from .importer import read_csv
    tally: dict = {}
    report: dict = {}
    rows, skipped = read_csv(a.file, a.channel, a.owner, a.name_labels, (a.sent_status or "").split(","), tally, report)
    sends = [r for r in rows if not r.get("stop")]
    if sends and not a.channel and not any(r.get("channel") for r in sends):
        # said once, here, and not as "invalid" under every row of the file
        raise ValueError(f"{a.file} doesn't say how these people were contacted: it has no channel column. Add "
                         "--channel email, --channel linkedin, --channel x or --channel other")
    lines = [r.pop("line") for r in rows]
    notes = {i: list(r.pop("warnings")) for i, r in enumerate(rows) if "warnings" in r}
    out: dict = {"applied": bool(a.apply), "summary": {}, "rows": [], "import_ids": []}
    parts = list(_parts(rows))
    for start, some in parts:                      # a long file goes up in parts; each part is all or nothing
        try:
            part = client.import_rows(some, apply=a.apply)
        except ClientError as e:
            if not (a.apply and start):
                raise
            raise ClientError(f"{e}\nThe first {start} rows of the file (to line {lines[start - 1]}) were imported "
                              "before this happened; the rest were not. Importing the same file again is safe: "
                              "what is already in is left as it is.") from None
        for k, n in part["summary"].items():
            out["summary"][k] = out["summary"].get(k, 0) + n
        out["rows"] += [dict(r, row=r["row"] + start) for r in part["rows"]]
        if part.get("import_id"):
            out["import_ids"].append(part["import_id"])
    for r in out["rows"]:
        if r.get("notes"):
            notes.setdefault(r["row"] - 1, []).extend(r["notes"])
    look = sum(out["summary"].get(k, 0) for k in ("invalid", "review"))       # left out, for a person to settle
    if a.json:
        print(json.dumps({"skipped": skipped, "notes": [{"line": lines[i], "notes": n} for i, n in sorted(notes.items())],
                          "statuses": [{"status": k, "read": v[0], "rows": v[1]} for k, v in tally.items()],
                          "columns": report.get("columns", []), "name_only": report.get("weak_only", 0),
                          **out}, indent=2))
        return 1 if look else 0
    _out(("APPLIED" if out["applied"] else "PREVIEW (nothing written; add --apply to write)") + f": {a.file}")
    if not rows:
        _out("  nothing to import: no row in this file is a sent message")
    for k in ("imported", "updated", "unchanged", "conflict", "review", "do_not_contact", "invalid"):
        if out["summary"].get(k):
            _out(f"  {k.replace('_', ' '):15} {out['summary'][k]}")
    if skipped:
        _out(f"  {'not sent, left out':15} {len(skipped)}")
    # which column was read as what, so a column that went unread is seen before anything is written
    read = [f"{c['name']} ({c['read']})" for c in report.get("columns", []) if c["read"]]
    unread = [c["name"] for c in report.get("columns", []) if not c["read"]]
    _out("  columns read: " + ", ".join(read[:20]))
    if unread:
        _out("  columns not read: " + ", ".join(unread[:20]) + (f", and {len(unread) - 20} more" if len(unread) > 20 else ""))
    if report.get("weak_only"):
        _out(f"  {report['weak_only']} row(s) have a name but no address or profile. A name never blocks anybody: a "
             "teammate who claims that person by their address will be told they are free.")
    if tally:                   # how the file's own words were read, so a wrong reading shows before anything is written
        for read in ("sent", "do not contact", "left out"):
            some = sorted(((n, k) for k, (r, n) in tally.items() if r == read), reverse=True)
            if some:
                _out(f"  status read as {read}: " + ", ".join(f"{k} ({n})" for n, k in some[:12])
                     + (f", and {len(some) - 12} more" if len(some) > 12 else ""))
        if any(r == "left out" for r, _ in tally.values()):
            _out("  If a status that was left out means the message went out, name it: --sent-status \"Stage 3,Nurture\"")
    if len(parts) > 1 and not out["applied"]:
        _out(f"  (previewed in {len(parts)} parts: a person listed twice in different parts counts as new in both)")
    for r in out["rows"]:
        if r["outcome"] in ("conflict", "review", "invalid"):
            _out(f"\n  line {lines[r['row'] - 1]}: {r['outcome'].upper()}: {r.get('reason', '')}")
            for m in r.get("matches") or []:
                _out("      " + _line(m))
    shown = sorted(notes.items())[:20]
    for i, texts in shown:
        _out(f"\n  line {lines[i]}: NOTE: " + "; ".join(texts))
    if len(notes) > len(shown):
        _out(f"\n  ... and {len(notes) - len(shown)} more rows with a note (see them all with --json)")
    if look:
        _out(f"\n{look} row(s) were left out and need a look: fix the file, or settle each one as shown above"
             + ("" if out["applied"] else ", before --apply") + ".")
    if out["import_ids"]:
        _out("\nThe wrong file, or read the wrong way? For an hour it can be taken back: oneknock undo-import "
             + " ".join(str(i) for i in out["import_ids"]))
    return 1 if look else 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):        # a label in a script this terminal can't show prints as "?":
        if hasattr(stream, "reconfigure"):          # it must not turn a granted claim into an error
            stream.reconfigure(errors="replace")
    ap = _Parser(prog="oneknock", description="One person, one knock.")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("--json", action="store_true", help="print the server's answer as JSON")
    ap.add_argument("--env-file", metavar="FILE",
                    help="for the upkeep commands on the server's machine: read the server's settings from this "
                         "file first, as the service does (for example /etc/oneknock.env)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="run the registry server")
    s.add_argument("--db", default="oneknock.db")
    s.add_argument("--accounts", metavar="DIR", help="email sign-in and projects, kept in this folder (replaces --db)")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8787)
    s.add_argument("--behind-tls", action="store_true",
                   help="you have put a TLS proxy or private network in front (needed to listen beyond localhost)")
    s.add_argument("--shared", action="store_true",
                   help="more than one machine will use this server (for example through a reverse proxy): "
                        "tokens are always required and a typed operator name is never trusted")
    s.add_argument("--verbose", action="store_true")

    o = sub.add_parser("operator", help="manage who may use a shared server")
    o.add_argument("action", choices=["add", "remove", "list"])
    o.add_argument("name", nargs="?")
    o.add_argument("--db", default="oneknock.db")

    us = sub.add_parser("user", help="who may sign in to a server with email sign-in")
    us.add_argument("action", choices=["add", "list", "plan", "remove", "code"])
    us.add_argument("email", nargs="?")
    us.add_argument("plan", nargs="?", default="", help="for `plan`: free, or team for an account that needs more room")
    us.add_argument("--accounts", metavar="DIR", required=True)
    us.add_argument("--yes", action="store_true", help="for `remove`: really erase the person and the projects they own")

    pr = sub.add_parser("project", help="the projects of a server with email sign-in")
    pr.add_argument("action", choices=["list", "owner", "adopt"])
    pr.add_argument("id", nargs="?", help="for `owner`: the project's id, as `list` shows it. For `adopt`: the old registry file")
    pr.add_argument("email", nargs="?", help="for `owner`: who gets the project")
    pr.add_argument("--accounts", metavar="DIR", required=True)
    pr.add_argument("--owner", metavar="EMAIL", help="for `adopt`: who owns the new project")
    pr.add_argument("--name", help="for `adopt`: the new project's name")
    pr.add_argument("--as", dest="as_", metavar="OPERATOR=EMAIL", action="append",
                    help="for `adopt`: hand an operator's claims and messages to this address; repeat for each operator")
    pr.add_argument("--apply", action="store_true", help="for `adopt`: do it (without this, nothing changes)")

    sc = sub.add_parser("scrub", help="erase labels and hints older than N days (fingerprints stay)")
    sc.add_argument("--days", type=float, required=True)
    sc.add_argument("--db", default="oneknock.db")
    sc.add_argument("--accounts", metavar="DIR", help="every project of a server with email sign-in")

    c = sub.add_parser("check", help="is this person free? (reserves nothing)")
    _add_ids(c)
    c = sub.add_parser("claim", help="reserve a person before contacting them")
    _add_ids(c)
    c.add_argument("--channel", required=True, choices=CHANNELS)
    c.add_argument("--label", help="text for the dashboard, e.g. a name; optional")
    c.add_argument("--hours", type=float, help="how long the claim lasts unused (default 72)")
    c.add_argument("--same-as", type=int, help="this is the same person as record NUMBER")
    c.add_argument("--different-person", action="store_true", help="the look-alike is somebody else")
    for name, hlp in (("sent", "record that the message went out"), ("release", "give up an unused claim"),
                      ("stop", "they said stop: do not contact, ever")):
        p = sub.add_parser(name, help=hlp)
        p.add_argument("person_id", nargs="?", type=int)
        _add_ids(p)
        if name == "sent":
            p.add_argument("--channel", choices=CHANNELS)
            p.add_argument("--note")
    rp = sub.add_parser("reply", help="record what came of a message")
    rp.add_argument("reply", choices=REPLIES)
    rp.add_argument("person_id", nargs="?", type=int)
    _add_ids(rp)
    ls = sub.add_parser("list", help="who is claimed or contacted")
    ls.add_argument("--state", choices=["claimed", "sent", "do_not_contact", "free", "expired"])
    ls.add_argument("--reply", choices=REPLIES, help="only people already contacted, by what came of it")
    ls.add_argument("--owner")
    ls.add_argument("--mine", action="store_true")
    ls.add_argument("--q")
    ls.add_argument("--limit", type=int, default=200, help="how many to show, newest first (200; at most 1000)")
    ls.add_argument("--offset", type=int, default=0, help="skip this many, to read on")
    sub.add_parser("stats", help="totals")
    un = sub.add_parser("undo-import", help="take an import back, within the hour; with no number, list the ones "
                                            "that still can be")
    un.add_argument("ids", nargs="*", type=int)
    ex = sub.add_parser("export", help="the whole list as a CSV file (labels and masked hints; no addresses are kept)")
    ex.add_argument("--out", metavar="FILE", help="write it here instead of printing it")
    im = sub.add_parser("import", help="bring past outreach in from a CSV (preview first)")
    im.add_argument("file")
    im.add_argument("--channel", choices=CHANNELS, help="for files with no channel column")
    im.add_argument("--owner", help="for files with no owner column")
    im.add_argument("--apply", action="store_true", help="write it (without this, nothing changes)")
    im.add_argument("--sent-status", metavar="WORDS",
                    help="statuses in this file that also mean a message was sent, separated by commas")
    im.add_argument("--name-labels", action="store_true",
                    help="label each person 'Name, Company' from the file, to recognise them in the list")

    a = ap.parse_args(argv)
    try:
        if a.env_file:
            _load_env(a.env_file)
        if a.cmd in ("user", "project", "operator", "scrub"):
            _as_owner(getattr(a, "accounts", None) or os.path.dirname(os.path.abspath(a.db)))
        if a.cmd == "serve":
            return _serve(a)
        if a.cmd == "user":
            return _user(a)
        if a.cmd == "project":
            return _project(a)
        if a.cmd == "operator":
            if a.action != "list" and not a.name:
                ap.error("give the operator's name")
            return _operator(a)
        if a.cmd == "scrub":
            return _scrub(a)
        client = Client()
        if a.cmd == "check":
            return _show(client.check(_ids(a)), a.json)
        if a.cmd == "claim":
            return _show(client.claim(_ids(a), a.channel, a.label, a.different_person, a.hours, a.same_as), a.json)
        if a.cmd in ("sent", "release", "stop", "reply"):
            ids = _ids(a) if any(_ids(a).values()) else None
            if a.person_id is None and not ids:
                ap.error("give the record number or an identifier")
            if a.cmd == "sent":
                return _show(client.sent(a.person_id, ids, a.channel, a.note), a.json)
            if a.cmd == "reply":
                return _show(client.reply(a.reply, a.person_id, ids), a.json)
            return _show((client.release if a.cmd == "release" else client.suppress)(a.person_id, ids), a.json)
        if a.cmd == "list":
            owner = client.me()["operator"] if a.mine else a.owner
            page = client.page(state=a.state, owner=owner, q=a.q, reply=a.reply, limit=a.limit, offset=a.offset)
            people, total = page["people"], page.get("total")
            print(json.dumps(people, indent=2) if a.json else _safe("\n".join(_line(v) for v in people)) or "(nobody)")
            upto = max(a.offset, 0) + len(people)
            if people and (len(people) >= min(a.limit, 1000) if total is None else total > upto):   # None: an older server
                print(f"({len(people)} shown{'' if total is None else f' of {total}'}: read on with --offset {upto}, or "
                      "narrow it with --state, --reply, --owner or --q.)", file=sys.stderr)
            return 0
        if a.cmd == "stats":
            st = client.stats()
            if a.json:
                print(json.dumps(st, indent=2))
            else:
                s_ = st["states"]
                _out(f"{st['people']} people: {s_['claimed']} claimed, {s_['sent']} contacted, "
                     f"{s_['do_not_contact']} do not contact")
                for name, n in sorted(st["owners"].items()):
                    _out(f"  {name}: {n['claimed']} claimed, {n['sent']} contacted")
                if st["double_holds"]:
                    print(f"  {st['double_holds']} double hold(s): two operators were each told yes before the "
                          "registry learned they meant one person")
            return 0
        if a.cmd == "undo-import":
            if not a.ids:
                mine = client.imports()
                if a.json:
                    print(json.dumps(mine, indent=2))
                elif not mine:
                    _out("No import of yours from the last hour is left to take back.")
                else:
                    for i in mine:
                        _out(f"import {i['import_id']}: {i['rows']} row(s); can be taken back for another "
                             f"{i['minutes_left']} minute(s)")
                    _out("Take one back with: oneknock undo-import " + str(mine[0]["import_id"]))
                return 0
            worst, answers = 0, []
            # The newest first: a long file went up in parts, and a person in two parts is settled by the later one.
            for n in sorted(set(a.ids), reverse=True):
                out = client.undo_import(n)
                answers.append(dict(out, import_id=n))
                if out["outcome"] == "undone":
                    said = (f"taken back. {out['undone']} people are as they were before it"
                            + (f"; {out['left']} had something recorded for them since and stay as they are" if out["left"] else ""))
                else:
                    worst = 1
                    said = {"too_late": "an import can be taken back for an hour, and only once; this one stays",
                            "not_yours": "this import was made by somebody else",
                            "not_found": "there is no import with that number"}.get(out["outcome"], out["outcome"])
                if not a.json:
                    _out(f"import {n}: {said}.")
            if a.json:
                print(json.dumps(answers, indent=2))
            return worst
        if a.cmd == "export":
            text = client.export()
            if a.out:
                with open(a.out, "x", encoding="utf-8-sig", newline="") as f:      # never over a file that is there
                    f.write(text)
                print(f"wrote {max(text.count(chr(10)) - 1, 0)} records to {a.out}")
            else:
                sys.stdout.write(text)
            return 0
        if a.cmd == "import":
            return _import(a, client)
    except (ClientError, ValueError, OSError, csv.Error, sqlite3.Error, OverflowError) as e:
        print(f"oneknock: {e}" + (" If you ran this by hand on the server's machine, give it the server's settings: "
                                  "oneknock --env-file /etc/oneknock.env ..." if type(e).__name__ == "WrongPepper" else ""),
              file=sys.stderr)
        return 1
    except Exception as e:      # noqa: BLE001  a refusal from the accounts (too many, not allowed) is not a crash
        if type(e).__name__ != "Refused":
            raise
        print(f"oneknock: {e}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
