"""oneknock: the command line.

  oneknock serve                              run the registry server (the one source of truth)
  oneknock check --email a@example.org              is this person free?
  oneknock claim --email a@example.org --channel email [--label "..."]
  oneknock sent 12            |  oneknock sent --email a@example.org
  oneknock release 12         |  oneknock stop --email a@example.org     (do not contact)
  oneknock list [--mine] [--state sent] [--q text]
  oneknock stats
  oneknock import history.csv --channel email --owner alice         (a preview; add --apply to write)
  oneknock serve --accounts DIR               the same, with email sign-in and projects
  oneknock user add EMAIL --accounts DIR      let somebody sign in (on the server's machine)
  oneknock operator add NAME | remove NAME | list                  (on the server's machine, without email sign-in)

Everything except `serve`, `user`, `operator` and `scrub` talks to the server at ONEKNOCK_URL; see client.py.
Exit status: 0 go ahead, 2 don't contact (taken, already contacted, possible match, do not contact), 1 something is wrong.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys

from . import __version__
from .client import Client, ClientError
from .identity import CHANNELS

GO = {"granted", "already_yours", "recorded", "released", "suppressed", "free", "yours"}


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
        bits.append(f"sent {v['sent_at'][:10]}")
    elif v.get("expires_at"):
        bits.append(f"until {v['expires_at'][:16].replace('T', ' ')} UTC")
    return "  ".join(bits) + "  " + who


def _show(out: dict, as_json: bool) -> int:
    word = out.get("outcome") or out.get("verdict")
    if as_json:
        print(json.dumps(out, indent=2))
    else:
        print(word.replace("_", " ").upper())
        if out.get("person"):
            print("  " + _line(out["person"]))
        for m in out.get("matches") or []:
            print(f"  {m.get('match', 'match')}: " + _line(m))
        if out.get("ignored"):
            print("  ignored (not usable): " + ", ".join(out["ignored"]))
        if word == "possible_match":
            print("  Nothing was reserved. If it is the same person: --same-as <number>. If not: --different-person.")
    return 0 if word in GO else 2


def _serve(a) -> int:
    from .registry import Registry
    from .server import make_server
    env = os.environ.get
    reg = acc = mailer = None
    if a.accounts:
        acc = _accounts(a)
        if env("ONEKNOCK_SMTP_URL"):
            from .mail import smtp_mailer
            mailer = smtp_mailer(env("ONEKNOCK_SMTP_URL"), env("ONEKNOCK_MAIL_FROM") or "")
    else:
        reg = Registry(a.db, pepper=env("ONEKNOCK_PEPPER"))
    httpd = make_server(reg, a.host, a.port, behind_tls=a.behind_tls, verbose=a.verbose, shared=a.shared,
                        accounts=acc, mailer=mailer, public_url=env("ONEKNOCK_PUBLIC_URL"), hosted=bool(env("ONEKNOCK_HOSTED")),
                        checkout=env("ONEKNOCK_CHECKOUT_URL"), repo=env("ONEKNOCK_REPO_URL"))
    mode = ("email sign-in" + ("" if mailer else ", codes are printed here") if acc else
            "shared: tokens required, always" if httpd.shared else
            "tokens required" if reg.operators() else "open mode: this machine only, no tokens")
    print(f"OneKnock {__version__} at http://{a.host}:{httpd.server_address[1]}  ({mode})  db: {a.accounts or a.db}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
    return 0


def _accounts(a):
    from .accounts import Accounts
    return Accounts(a.accounts, pepper=os.environ.get("ONEKNOCK_PEPPER"),
                    signup=os.environ.get("ONEKNOCK_SIGNUP") or "invite", plans=bool(os.environ.get("ONEKNOCK_HOSTED")))


def _user(a) -> int:
    acc = _accounts(a)
    if a.action == "plan":
        acc.set_plan(a.email or "", a.plan)
        print(f"{a.email} is on the {a.plan} plan")
        return 0
    if a.action == "remove":
        from .accounts import clean_email
        email = clean_email(a.email or "")
        if email not in acc.users():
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


def _operator(a) -> int:
    from .registry import Registry
    reg = Registry(a.db, pepper=os.environ.get("ONEKNOCK_PEPPER"))
    if a.action == "add":
        token = reg.add_operator(a.name)
        print(f"Operator {a.name} added. Their token, shown this once (only its hash is stored):\n\n  {token}\n\n"
              "Give it to them privately. From now on the server requires a token on every call.")
    elif a.action == "remove":
        print("removed" if reg.remove_operator(a.name) else "no such operator")
    else:
        print("\n".join(reg.operators()) or "(none: the server runs in open mode, this machine only)")
    return 0


CHUNK = 5000        # the most rows the server takes in one request


def _import(a, client: Client) -> int:
    from .importer import read_csv
    rows, skipped = read_csv(a.file, a.channel, a.owner, a.name_labels)
    lines = [r.pop("line") for r in rows]
    notes = {i: list(r.pop("warnings")) for i, r in enumerate(rows) if "warnings" in r}
    out: dict = {"applied": bool(a.apply), "summary": {}, "rows": []}
    for start in range(0, len(rows), CHUNK):       # a long file goes up in parts; each part is all or nothing
        part = client.import_rows(rows[start:start + CHUNK], apply=a.apply)
        for k, n in part["summary"].items():
            out["summary"][k] = out["summary"].get(k, 0) + n
        out["rows"] += [dict(r, row=r["row"] + start) for r in part["rows"]]
    for r in out["rows"]:
        if r.get("notes"):
            notes.setdefault(r["row"] - 1, []).extend(r["notes"])
    if a.json:
        print(json.dumps({"skipped": skipped, "notes": [{"line": lines[i], "notes": n} for i, n in sorted(notes.items())],
                          **out}, indent=2))
        return 0
    print(("APPLIED" if out["applied"] else "PREVIEW (nothing written; add --apply to write)") + f": {a.file}")
    if not rows:
        print("  nothing to import: no row in this file is a sent message")
    for k in ("imported", "updated", "unchanged", "conflict", "review", "do_not_contact", "invalid"):
        if out["summary"].get(k):
            print(f"  {k.replace('_', ' '):15} {out['summary'][k]}")
    if skipped:
        print(f"  {'not sent, left out':15} {len(skipped)}")
    if len(rows) > CHUNK and not out["applied"]:
        print(f"  (previewed in parts of {CHUNK} rows: a person listed twice in different parts counts as new in both)")
    for r in out["rows"]:
        if r["outcome"] in ("conflict", "review", "invalid"):
            print(f"\n  line {lines[r['row'] - 1]}: {r['outcome'].upper()}: {r.get('reason', '')}")
            for m in r.get("matches") or []:
                print("      " + _line(m))
    shown = sorted(notes.items())[:20]
    for i, texts in shown:
        print(f"\n  line {lines[i]}: NOTE: " + "; ".join(texts))
    if len(notes) > len(shown):
        print(f"\n  ... and {len(notes) - len(shown)} more rows with a note (see them all with --json)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="oneknock", description="One person, one knock.")
    ap.add_argument("--version", action="version", version=__version__)
    ap.add_argument("--json", action="store_true", help="print the server's answer as JSON")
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
    us.add_argument("action", choices=["add", "list", "plan", "remove"])
    us.add_argument("email", nargs="?")
    us.add_argument("plan", nargs="?", default="", help="free or team, for `plan`")
    us.add_argument("--accounts", metavar="DIR", required=True)
    us.add_argument("--yes", action="store_true", help="for `remove`: really erase the person and the projects they own")

    sc = sub.add_parser("scrub", help="erase labels and hints older than N days (fingerprints stay)")
    sc.add_argument("--days", type=float, required=True)
    sc.add_argument("--db", default="oneknock.db")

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
    ls = sub.add_parser("list", help="who is claimed or contacted")
    ls.add_argument("--state", choices=["claimed", "sent", "do_not_contact", "free", "expired"])
    ls.add_argument("--owner")
    ls.add_argument("--mine", action="store_true")
    ls.add_argument("--q")
    sub.add_parser("stats", help="totals")
    im = sub.add_parser("import", help="bring past outreach in from a CSV (preview first)")
    im.add_argument("file")
    im.add_argument("--channel", choices=CHANNELS, help="for files with no channel column")
    im.add_argument("--owner", help="for files with no owner column")
    im.add_argument("--apply", action="store_true", help="write it (without this, nothing changes)")
    im.add_argument("--name-labels", action="store_true",
                    help="label each person 'Name, Company' from the file, to recognise them in the list")

    a = ap.parse_args(argv)
    try:
        if a.cmd == "serve":
            return _serve(a)
        if a.cmd == "user":
            return _user(a)
        if a.cmd == "operator":
            if a.action != "list" and not a.name:
                ap.error("give the operator's name")
            return _operator(a)
        if a.cmd == "scrub":
            from .registry import Registry
            print(f"scrubbed {Registry(a.db).scrub(a.days)} records")
            return 0
        client = Client()
        if a.cmd == "check":
            return _show(client.check(_ids(a)), a.json)
        if a.cmd == "claim":
            return _show(client.claim(_ids(a), a.channel, a.label, a.different_person, a.hours, a.same_as), a.json)
        if a.cmd in ("sent", "release", "stop"):
            ids = _ids(a) if any(_ids(a).values()) else None
            if a.person_id is None and not ids:
                ap.error("give the record number or an identifier")
            if a.cmd == "sent":
                return _show(client.sent(a.person_id, ids, a.channel, a.note), a.json)
            return _show((client.release if a.cmd == "release" else client.suppress)(a.person_id, ids), a.json)
        if a.cmd == "list":
            owner = client.me()["operator"] if a.mine else a.owner
            people = client.people(state=a.state, owner=owner, q=a.q)
            print(json.dumps(people, indent=2) if a.json else "\n".join(_line(v) for v in people) or "(nobody)")
            return 0
        if a.cmd == "stats":
            st = client.stats()
            if a.json:
                print(json.dumps(st, indent=2))
            else:
                s_ = st["states"]
                print(f"{st['people']} people: {s_['claimed']} claimed, {s_['sent']} contacted, "
                      f"{s_['do_not_contact']} do not contact")
                for name, n in sorted(st["owners"].items()):
                    print(f"  {name}: {n['claimed']} claimed, {n['sent']} contacted")
                if st["double_holds"]:
                    print(f"  {st['double_holds']} double hold(s): two operators were each told yes before the "
                          "registry learned they meant one person")
            return 0
        if a.cmd == "import":
            return _import(a, client)
    except (ClientError, ValueError, OSError, csv.Error) as e:
        print(f"oneknock: {e}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    sys.exit(main())
