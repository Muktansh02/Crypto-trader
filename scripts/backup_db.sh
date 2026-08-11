#!/usr/bin/env bash
# Portable PostgreSQL backup (task spec §"DATABASE BACKUPS"/"BACKUP SAFETY").
#
# Works against any DATABASE_URL pointing at a real Postgres/TimescaleDB
# instance — local docker-compose, or a managed free-tier provider without
# its own automated-backup feature (see docs/production-demo-deployment.md
# for the free-tier analysis). Dumps in pg_dump custom format (-Fc), which
# `pg_restore` can restore selectively and which compresses by default.
#
# Usage: ./scripts/backup_db.sh [output_dir] [retention_days]
#   DATABASE_URL must be set (a postgresql://... URL — NOT the
#   postgresql+asyncpg:// SQLAlchemy driver form the app uses internally).
#
# Backup safety: the dump contains only what's in the database — exchange
# credentials are envelope-encrypted at rest (app/services/credential_vault.py),
# so a dump never contains a plaintext CoinDCX/LLM API key. The
# CREDENTIAL_VAULT_MASTER_KEY that could decrypt them lives only in the
# environment/secrets manager, never in the database, so it is never in a
# dump either. This script itself never logs DATABASE_URL (which does
# contain the DB password) to stdout.
set -euo pipefail

OUTPUT_DIR="${1:-backups}"
RETENTION_DAYS="${2:-14}"

if [ -z "${DATABASE_URL:-}" ]; then
  echo "DATABASE_URL must be set (postgresql://user:pass@host:port/dbname)" >&2
  exit 1
fi

if ! command -v pg_dump >/dev/null 2>&1; then
  echo "pg_dump is required (postgresql-client package)" >&2
  exit 1
fi

# The app's own DATABASE_URL uses the `postgresql+asyncpg://` SQLAlchemy
# driver scheme; pg_dump needs the plain `postgresql://` scheme.
PG_DUMP_URL="${DATABASE_URL/postgresql+asyncpg:\/\//postgresql://}"

mkdir -p "$OUTPUT_DIR"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT_FILE="$OUTPUT_DIR/crypto-trader-${TIMESTAMP}.dump"

echo "Backing up database to $OUT_FILE ..."
pg_dump --dbname="$PG_DUMP_URL" --format=custom --file="$OUT_FILE"
echo "Backup complete: $(du -h "$OUT_FILE" | cut -f1) $OUT_FILE"

# Retention (task spec "BACKUP RETENTION") — delete backups older than N days.
find "$OUTPUT_DIR" -name 'crypto-trader-*.dump' -mtime "+${RETENTION_DAYS}" -print -delete

echo "Retention: keeping backups from the last ${RETENTION_DAYS} day(s) in $OUTPUT_DIR"
