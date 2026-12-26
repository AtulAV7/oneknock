#!/usr/bin/env bash
# One archive a day with a consistent, checked copy of every live database, kept 14 days. With BACKUP_SAS_URL in
# /etc/oneknock-backup.env (a write-only SAS URL for an Azure blob container) each archive also leaves the machine.
set -euo pipefail
dir=${ONEKNOCK_DATA:-/var/lib/oneknock}
f="$dir/backups/oneknock-$(date -u +%F).tar.gz"
mkdir -p "$dir/backups"
tmp=$(mktemp -d "$dir/backups/.tmp-XXXXXX")
trap 'rm -rf "$tmp"' EXIT
python3 -c 'import pathlib, sqlite3, sys
src, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
found = [*src.glob("*.db"), *src.glob("projects/*.db")]
assert found, "no database to back up"
for db in found:
    to = out / db.relative_to(src)
    to.parent.mkdir(exist_ok=True)
    a, b = sqlite3.connect(db), sqlite3.connect(to)
    a.backup(b)
    assert b.execute("PRAGMA integrity_check").fetchone()[0] == "ok", db
    b.close()' "$dir" "$tmp"
tar -czf "$tmp.tar.gz" -C "$tmp" . && mv "$tmp.tar.gz" "$f"
find "$dir/backups" -maxdepth 1 -name 'oneknock-*' -mtime +14 -delete
if [[ -n "${BACKUP_SAS_URL:-}" ]]; then      # the URL goes in on stdin, so it never shows in the process list
  printf 'url = "%s/%s?%s"\n' "${BACKUP_SAS_URL%%\?*}" "$(basename "$f")" "${BACKUP_SAS_URL#*\?}" |
    curl -fsS -K - -X PUT -H "x-ms-blob-type: BlockBlob" --data-binary "@$f"
fi
