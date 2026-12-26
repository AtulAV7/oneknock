#!/usr/bin/env bash
# A consistent copy of the live database, kept 14 days. With BACKUP_SAS_URL in /etc/oneknock-backup.env (a write-only
# SAS URL for an Azure blob container) each copy also leaves the machine.
set -euo pipefail
dir=${ONEKNOCK_DATA:-/var/lib/oneknock}
f="$dir/backups/oneknock-$(date -u +%F).db"
mkdir -p "$dir/backups"
rm -f "$f.tmp"
python3 -c 'import sqlite3, sys
src, dst = sqlite3.connect(sys.argv[1]), sqlite3.connect(sys.argv[2])
src.backup(dst)
assert dst.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
dst.close()' "$dir/registry.db" "$f.tmp"
mv "$f.tmp" "$f"
find "$dir/backups" -name 'oneknock-*.db' -mtime +14 -delete
if [[ -n "${BACKUP_SAS_URL:-}" ]]; then      # the URL goes in on stdin, so it never shows in the process list
  printf 'url = "%s/%s?%s"\n' "${BACKUP_SAS_URL%%\?*}" "$(basename "$f")" "${BACKUP_SAS_URL#*\?}" |
    curl -fsS -K - -X PUT -H "x-ms-blob-type: BlockBlob" --data-binary "@$f"
fi
