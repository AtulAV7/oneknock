"""Turn what an operator knows about a person into comparable identifiers.

A person can be known by an email address, a LinkedIn profile, an X handle, or only a name and an organisation.
The first three are *strong*: the same value means the same person. Name plus organisation is *weak*: it suggests
the same person but cannot prove it (two people called Wei Zhang work at most large hospitals).

Strong identifiers are matched exactly. The only rewriting done is what the provider itself guarantees:

- letter case is ignored (mail domains by standard, mailbox names by every mainstream provider; LinkedIn and X
  treat profile names and handles as case-insensitive);
- for gmail.com and googlemail.com only, dots and a "+tag" are dropped and the two domains are one, because Google
  documents that all of those reach the same mailbox. On any other domain a.rao@, arao@ and a.rao+news@ stay three
  different addresses: other providers make no such promise.

Anything looser is weak and only ever raises a question for a person to answer. A weak match never links two
records by itself.

The registry never stores the identifier itself. It stores a fingerprint (SHA-256, or HMAC-SHA-256 when the server
has a pepper) and a short masked hint for people reading the dashboard.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import unicodedata
from dataclasses import dataclass
from urllib.parse import unquote, urlparse

CHANNELS = ("email", "linkedin", "x", "other")
REPLIES = ("none", "replied", "signed_up")         # how far a contacted person got; "none" is stored as NULL
STRONG_KINDS = ("email", "linkedin", "x")
FIELDS = ("email", "linkedin", "x", "name", "org")
MAX_TEXT = 500      # no real identifier is longer, and matching a very long one can take minutes

_EMAIL = re.compile(r"^[a-z0-9._%+'-]+@[a-z0-9-]+(\.[a-z0-9-]+)+$")
_X_HANDLE = re.compile(r"^[a-z0-9_]{1,15}$")
_X_NOT_PEOPLE = {"home", "i", "search", "intent", "share", "hashtag", "explore", "settings", "messages",
                 "notifications", "compose", "login", "signup", "tos", "privacy", "about", "jobs", "help", "logout",
                 "account", "download", "following", "followers", "bookmarks", "communities", "lists", "premium",
                 "en", "status", "statuses", "who_to_follow", "topics", "support", "verified"}
# What people type into a cell when there is nothing to put there. Never an identifier: taken for one, every row
# that says "none" becomes the same person.
PLACEHOLDERS = {"none", "null", "nil", "na", "n/a", "nan", "unknown", "tbd", "tbc", "todo", "yes", "no", "true",
                "false", "same", "ditto", "test", "pending", "missing", "blank", "empty", "linkedin", "twitter",
                "x", "xx", "xxx", "0", "1", "-", "--", "?", "none yet", "not found", "not available"}
_LINKEDIN_SLUG = re.compile(r"^[\w%-]{3,100}$", re.UNICODE)
_GOOGLE = {"gmail.com", "googlemail.com"}
_TITLES = {"dr", "prof", "professor", "mr", "mrs", "ms", "miss", "mx", "sir", "md", "phd", "mbbs", "ms", "jr", "sr"}
_ORG_NOISE = {"inc", "ltd", "llc", "llp", "plc", "pvt", "private", "limited", "gmbh", "corp", "corporation", "co",
              "company", "the", "ag", "sa", "bv", "pte"}


@dataclass(frozen=True)
class Alias:
    kind: str       # email | linkedin | x | name_org
    value: str      # normalised; used for the fingerprint and then thrown away
    strong: bool
    hint: str       # masked, safe to show


_AROUND = " \t\r\n\u00a0\u200b\u200e\u200f\ufeff"      # spaces, and the invisible marks a copy from a web page brings


def norm_email(raw: str) -> str | None:
    s = raw.strip(_AROUND).lower()
    if s.startswith("mailto:"):
        s = s[7:]
    m = re.search(r"<([^>]+)>", s)          # "Name <a@example.org>"
    if m:
        s = m.group(1).strip(_AROUND).removeprefix("mailto:")
    s = s.split("?")[0]
    # What a spreadsheet cell or a pasted sentence leaves around an address is not part of it: a comma, a full stop,
    # a bracket, a pair of quotes. None of these can end a domain or (for the opening ones) start a mailbox name.
    if len(s) > 2 and s[0] == s[-1] and s[0] in "\"'":
        s = s[1:-1]
    s = s.rstrip(",;:.)>" + _AROUND).lstrip("(<" + _AROUND)
    if not _EMAIL.match(s):
        return None
    local, domain = s.rsplit("@", 1)
    if domain in _GOOGLE:                   # documented by Google: dots and +tags are ignored, one mailbox
        local, domain = local.split("+", 1)[0].replace(".", ""), "gmail.com"
    return f"{local}@{domain}" if local else None


def loose_email(norm: str) -> str | None:
    """The address without its +tag, for domains where we can't know whether the tag matters. Weak: a tagged and
    an untagged address on such a domain are flagged for review, never treated as one person."""
    local, domain = norm.rsplit("@", 1)
    if domain == "gmail.com":
        return None                         # already exact
    base = local.split("+", 1)[0]
    return f"{base}@{domain}" if base else None


def norm_linkedin(raw: str) -> str | None:
    s = raw.strip()
    if not s:
        return None
    if "linkedin.com" in s.lower():
        if "//" not in s:
            s = "https://" + s
        try:
            parts = [p for p in urlparse(s).path.split("/") if p]
        except ValueError:                                  # brackets, full-width slashes: not a link we can read
            return None
        if parts[:1] and parts[0].lower() in ("mwlite", "comm"):       # the mobile and the email-link forms
            parts = parts[1:]
        if len(parts) < 2 or parts[0].lower() != "in":     # company pages, search links, old /pub/ URLs
            return None
        slug = parts[1]
    else:
        slug = s.removeprefix("in/").strip("/")
    slug = unquote(slug).lower()
    if slug in PLACEHOLDERS or slug.isdigit():
        return None
    return slug if _LINKEDIN_SLUG.match(slug) and "/" not in slug and " " not in slug else None


def norm_x(raw: str) -> str | None:
    s = raw.strip()
    low = s.lower()
    if "twitter.com" in low or "x.com" in low:
        if "//" not in s:
            s = "https://" + s
        try:
            u = urlparse(s)
            host = (u.hostname or "").removeprefix("www.").removeprefix("mobile.").removeprefix("m.")
        except ValueError:
            return None
        if host not in ("x.com", "twitter.com"):
            return None
        parts = [p for p in u.path.split("/") if p]
        if not parts:
            return None
        s = parts[0]
    s = s.lstrip("@").lower()
    return s if _X_HANDLE.match(s) and s not in _X_NOT_PEOPLE and s not in PLACEHOLDERS else None


def _words(raw: str) -> list[str]:
    s = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).split()


def norm_name_org(name: str, org: str) -> str | None:
    """Order-free name tokens (no titles, no initials) plus the organisation without legal suffixes."""
    n = sorted(w for w in _words(name) if w not in _TITLES and len(w) > 1)
    o = [w for w in _words(org) if w not in _ORG_NOISE]
    if len(n) < 2 or not o:
        return None
    return " ".join(n) + "|" + " ".join(o)


def _mask(s: str, keep: int = 2) -> str:
    return s[:keep] + "•" * 3


def identify(raw: dict) -> tuple[list[Alias], list[str]]:
    """The usable identifiers in `raw` (keys: email, linkedin, x, name, org) and the fields that were ignored."""
    out: list[Alias] = []
    if not isinstance(raw, dict):               # a list or a string where the identifiers belong: nothing usable
        raw = {}
    # too long to be an identifier, or not text at all: reported, never worked on
    ignored: list[str] = [k for k in FIELDS if raw.get(k) is not None
                          and (not isinstance(raw[k], str) or len(raw[k]) > MAX_TEXT)]

    def text(key: str) -> str:
        v = raw.get(key)
        v = v.strip() if isinstance(v, str) and key not in ignored else ""
        return "" if v.lower() in PLACEHOLDERS else v           # "none" in a cell means the cell is empty

    if text("email"):
        v = norm_email(text("email"))
        if v:
            local, domain = v.split("@")
            out.append(Alias("email", v, True, f"{local[:1]}•••@{domain}"))
            if loose_email(v):
                out.append(Alias("email_loose", loose_email(v), False, f"{local[:1]}•••@{domain}"))
        else:
            ignored.append("email")
    if text("linkedin"):
        v = norm_linkedin(text("linkedin"))
        if v:
            out.append(Alias("linkedin", v, True, "in/" + _mask(v, 3)))
        else:
            ignored.append("linkedin")
    if text("x"):
        v = norm_x(text("x"))
        if v:
            out.append(Alias("x", v, True, "@" + _mask(v)))
        else:
            ignored.append("x")
    if text("name") or text("org"):
        v = norm_name_org(text("name"), text("org"))
        if v:
            initials = "".join(w[:1].upper() for w in _words(text("name")) if w not in _TITLES)[:3]
            org = " ".join("".join(ch if ch.isprintable() else " " for ch in text("org")).split())[:24]
            out.append(Alias("name_org", v, False, f"{initials} at {org}"))
        else:
            ignored.append("name+org")       # a name without an organisation is too common to match on
    return out, ignored


def fingerprint(alias: Alias, pepper: str | None = None) -> str:
    msg = f"{alias.kind}:{alias.value}".encode()
    if pepper:
        return hmac.new(pepper.encode(), msg, hashlib.sha256).hexdigest()
    return hashlib.sha256(msg).hexdigest()
