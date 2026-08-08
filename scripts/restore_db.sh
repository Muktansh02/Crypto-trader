#!/usr/bin/env bash
# Restore a PostgreSQL backup produced by scripts/backup_db.sh
# (task spec §"DATABASE BACKUPS"/"BACKUP/RESTORE TEST").
#
# Usage: ./scripts/restore_db.sh <backup_file> --yes
#   DATABASE_URL must be set and point at the TARGET database to restore
#   into. Requires the explicit --yes flag — this is a destructive
#   operation (--clean drops existing objects before recreating them) and
#   must never run against a database by accident.
set -euo pipefail

BACKUP_FILE="${1:-}"
CONFIRM="${2:-}"

if [ -z "$BACKUP_FILE" ] || [ "$CONFIRM" != "--yes" ]; then
  echo "Usage: $0 <backup_file> --yes" >&2
  echo "(the --yes flag is required — this drops and recreates schema objects)" >&2
  exit 1
fi

if [ ! -f "$BACKUP_FILE" ]; then
  echo "Backup file not found: $BACKUP_FILE" >&2
  exit 1
fi

if [ -z "${DATABASE_URL:-}" ]; then
  echo "DATABASE_URL must be set (postgresql://user:pass@host:port/dbname)" >&2
  exit 1
fi

if ! command -v pg_restore >/dev/null 2>&1; then
  echo "pg_restore is required (postgresql-client package)" >&2
  exit 1
fi

PG_RESTORE_URL="${DATABASE_URL/postgresql+asyncpg:\/\//postgresql://}"

echo "Restoring $BACKUP_FILE into the target database ..."
pg_restore --dbname="$PG_RESTORE_URL" --clean --if-exists --no-owner --no-privileges "$BACKUP_FILE"

# Integrity check (task spec "BACKUP/RESTORE TEST": "backup, restore,
# integrity check") — a handful of core tables must exist and be queryable
# post-restore, not just "pg_restore exited 0".
echo "Verifying restored schema ..."
psql --dbname="$PG_RESTORE_URL" -c "SELECT count(*) AS user_count FROM users;" \
  -c "SELECT count(*) AS demo_account_count FROM demo_accounts;"

echo "Restore complete and verified."
