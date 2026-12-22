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
"""
from __future__ import annotations

import csv
import re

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


def read_csv(path: str, default_channel: str | None = None, default_owner: str | None = None
             ) -> tuple[list[dict], list[dict]]:
    """(rows to import, rows left out with the reason). Row numbers count from 2, as a spreadsheet shows them."""
    if default_channel and default_channel not in CHANNELS:
        raise ValueError(f"channel must be one of {', '.join(CHANNELS)}")
    rows, skipped = [], []
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        found = {}
        for h in reader.fieldnames or []:
            for field, names in _COLUMNS.items():
                if _key(h) in [_key(n) for n in names] and field not in found:
                    found[field] = h
        if not any(k in found for k in ("email", "linkedin", "x", "name", "first")):
            raise ValueError("no column this importer recognises as an identifier (email, linkedin, x, name)")
        for line, r in enumerate(reader, 2):
            def get(field):
                return (r.get(found[field]) or "").strip() if field in found else ""
            status = get("status")
            if status and (_NOT_SENT.search(status) or not _SENT.search(status)):
                skipped.append({"line": line, "reason": f"status {status[:30]!r} is not a sent message"})
                continue
            when = _DATE.search(get("sent_at")) or _DATE.search(status)
            name = get("name") or " ".join(x for x in (get("first"), get("last")) if x)
            rows.append({
                "line": line,
                "identifiers": {"email": get("email"), "linkedin": get("linkedin"), "x": get("x"),
                                "name": name, "org": get("org")},
                "channel": (get("channel") or default_channel or "").lower(),
                "owner": get("owner") or default_owner or "",
                "sent_at": when.group(0).replace(" ", "T") if when else None,
                "label": get("label") or None,
                "same_as": get("same_as") or None,
                "distinct": get("distinct") or None,
            })
    return rows, skipped
