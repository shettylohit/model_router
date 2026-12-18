#!/usr/bin/env bash
set -Eeuo pipefail

BACKUP_DIR="/home/ubuntu/ai-model-router-backups"
CONTAINER="ai-router-postgres"
TIMESTAMP=$(date +%Y%m%d-%H%M%S)
BACKUP_FILE="${BACKUP_DIR}/ai-router-db-${TIMESTAMP}.sql.gz"
TEMP_FILE="${BACKUP_FILE}.tmp"

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"

cleanup() {
    rm -f "$TEMP_FILE"
}
trap cleanup EXIT

echo "[$(date)] Starting PostgreSQL backup..."

sudo docker exec "$CONTAINER" sh -c \
  'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
  | gzip -c > "$TEMP_FILE"

gzip -t "$TEMP_FILE"
mv "$TEMP_FILE" "$BACKUP_FILE"

chmod 600 "$BACKUP_FILE"

(
    cd "$BACKUP_DIR"
    sha256sum "$(basename "$BACKUP_FILE")" > "$(basename "$BACKUP_FILE").sha256"
)

echo "[$(date)] Backup successful:"
ls -lh "$BACKUP_FILE"

echo "[$(date)] Integrity:"
gzip -t "$BACKUP_FILE" && echo "GZIP integrity passed"

echo "[$(date)] Removing backups older than 7 days..."
find "$BACKUP_DIR" -type f \
  \( -name 'ai-router-db-*.sql.gz' -o -name 'ai-router-db-*.sql.gz.sha256' \) \
  -mtime +7 -delete

echo "[$(date)] Backup process completed."
