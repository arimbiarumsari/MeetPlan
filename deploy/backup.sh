#!/usr/bin/env bash
# SQLite online backup keeps the database consistent while the app is running.
set -euo pipefail
destination="${1:?Usage: bash deploy/backup.sh /absolute/path/backup.db}"
docker compose -f deploy/compose.yml exec -T meetplan python -c \
 'import sqlite3,sys; source=sqlite3.connect("/data/meetplan.db"); target=sqlite3.connect("/tmp/backup.db"); source.backup(target); target.close(); source.close(); sys.stdout.buffer.write(open("/tmp/backup.db","rb").read())' > "$destination"
echo "Backup saved: $destination"
