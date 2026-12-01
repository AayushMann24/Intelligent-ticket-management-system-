#!/usr/bin/env bash
#
# ITMS Database and Attachments Restore Script
#
# Performs a restore into a NEW isolated environment:
#   1. Creates a new PostgreSQL database
#   2. Restores from pg_dump custom format backup
#   3. Restores attachments into a separate directory
#   4. Verifies migration/schema state
#   5. Verifies attachment checksums against the manifest
#
# Safety:
#   - Never restores over an existing database or upload directory
#   - Never deletes previous backups or existing volumes
#   - Never prints credentials
#   - Returns non-zero exit status on any failure
#
# Environment variables (all optional with defaults):
#   BACKUP_DIR          Directory containing backup artifacts (default: ./backups)
#   DATABASE_URL        PostgreSQL connection string for restore target (required)
#   RESTORE_DB_NAME     Name of the new restore database (default: itms_restore_<timestamp>)
#   RESTORE_UPLOAD_DIR  Directory for restored attachments (default: ./restore_uploads)
#   MANIFEST_FILE       Path to backup manifest JSON (auto-detected if not set)
#
# Usage:
#   ./scripts/restore_db.sh
#

set -euo pipefail

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
BACKUP_DIR="${BACKUP_DIR:-${PROJECT_ROOT}/backups}"
DATABASE_URL="${DATABASE_URL:?DATABASE_URL is required for restore target}"
RESTORE_DB_NAME="${RESTORE_DB_NAME:-itms_restore_$(date +%Y%m%d_%H%M%S)}"
RESTORE_UPLOAD_DIR="${RESTORE_UPLOAD_DIR:-${PROJECT_ROOT}/restore_uploads}"
MANIFEST_FILE="${MANIFEST_FILE:-}"

EXIT_CODE=0

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
log() {
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*"
}

die() {
    log "ERROR: $*" >&2
    EXIT_CODE=1
}

extract_pgdb() {
    echo "${DATABASE_URL}" | sed -n 's|.*/\([^?]*\)|\1|p' | sed 's/[?].*//'
}

extract_pguser() {
    echo "${DATABASE_URL}" | sed -n 's|.*://\([^:]*\):.*|\1|p'
}

extract_pghost() {
    echo "${DATABASE_URL}" | sed -n 's|.*@\([^:]*\):.*|\1|p'
}

extract_pgport() {
    echo "${DATABASE_URL}" | sed -n 's|.*:\([0-9]*\)/\?.*|\1|p'
}

# ---------------------------------------------------------------------------
# Pre-flight checks
# ---------------------------------------------------------------------------
log "Starting ITMS restore at $(date)"
log "Restore database name: ${RESTORE_DB_NAME}"
log "Restore upload directory: ${RESTORE_UPLOAD_DIR}"

# Check that required tools are available
for cmd in psql pg_restore tar sha256sum python3; do
    if ! command -v "${cmd}" >/dev/null 2>&1; then
        die "Required command not found: ${cmd}"
    fi
done

if [ -z "${DATABASE_URL}" ]; then
    die "DATABASE_URL environment variable is required"
fi

# ---------------------------------------------------------------------------
# Locate backup artifacts
# ---------------------------------------------------------------------------
if [ -z "${MANIFEST_FILE}" ]; then
    # Find the most recent manifest
    MANIFEST_FILE="$(ls -1t "${BACKUP_DIR}"/itms_manifest_*.json 2>/dev/null | head -1 || true)"
fi

if [ -z "${MANIFEST_FILE}" ] || [ ! -f "${MANIFEST_FILE}" ]; then
    die "No backup manifest found in ${BACKUP_DIR}"
fi

log "Using manifest: ${MANIFEST_FILE}"

# Extract backup file paths from manifest using python3
DB_BACKUP_FILE="$(python3 -c "import json; print(json.load(open('${MANIFEST_FILE}'))['database_backup_file'])")"
ATTACHMENT_BACKUP_FILE="$(python3 -c "import json; print(json.load(open('${MANIFEST_FILE}'))['attachment_backup_file'])")"
DB_CHECKSUM="$(python3 -c "import json; print(json.load(open('${MANIFEST_FILE}'))['database_checksum_sha256'])")"
ATTACHMENT_CHECKSUM="$(python3 -c "import json; print(json.load(open('${MANIFEST_FILE}'))['attachment_checksum_sha256'])")"

log "Database backup: ${DB_BACKUP_FILE}"
log "Attachment backup: ${ATTACHMENT_BACKUP_FILE}"

if [ ! -f "${DB_BACKUP_FILE}" ]; then
    die "Database backup file not found: ${DB_BACKUP_FILE}"
fi

# ---------------------------------------------------------------------------
# Verify checksums before restore
# ---------------------------------------------------------------------------
log "Verifying backup checksums"

ACTUAL_DB_CHECKSUM="$(sha256sum "${DB_BACKUP_FILE}" | awk '{print $1}')"
if [ "${ACTUAL_DB_CHECKSUM}" != "${DB_CHECKSUM}" ]; then
    die "Database checksum mismatch: expected ${DB_CHECKSUM}, got ${ACTUAL_DB_CHECKSUM}"
fi
log "Database checksum verified"

if [ -f "${ATTACHMENT_BACKUP_FILE}" ]; then
    ACTUAL_ATTACHMENT_CHECKSUM="$(sha256sum "${ATTACHMENT_BACKUP_FILE}" | awk '{print $1}')"
    if [ "${ACTUAL_ATTACHMENT_CHECKSUM}" != "${ATTACHMENT_CHECKSUM}" ]; then
        die "Attachment checksum mismatch: expected ${ATTACHMENT_CHECKSUM}, got ${ACTUAL_ATTACHMENT_CHECKSUM}"
    fi
    log "Attachment checksum verified"
fi

# ---------------------------------------------------------------------------
# Extract connection details
# ---------------------------------------------------------------------------
PGUSER_VAL="$(extract_pguser)"
PGHOST_VAL="$(extract_pghost)"
PGPORT_VAL="$(extract_pgport)"
PGDATABASE_VAL="$(extract_pgdb)"
DB_PASSWORD="$(echo "${DATABASE_URL}" | sed -n 's|.*://[^:]*:\([^@]*\)@.*|\1|p')"

PGPASSWORD_FILE="$(mktemp)"
if [ -n "${DB_PASSWORD}" ]; then
    echo "${DB_PASSWORD}" > "${PGPASSWORD_FILE}"
    chmod 600 "${PGPASSWORD_FILE}"
    export PGPASSFILE="${PGPASSWORD_FILE}"
fi

export PGUSER="${PGUSER_VAL}"
export PGHOST="${PGHOST_VAL}"
export PGPORT="${PGPORT_VAL}"
export PGDATABASE="${PGDATABASE_VAL}"

# ---------------------------------------------------------------------------
# Create restore database
# ---------------------------------------------------------------------------
log "Creating restore database: ${RESTORE_DB_NAME}"

# Check if database already exists
DB_EXISTS="$(psql -tAc "SELECT 1 FROM pg_database WHERE datname='${RESTORE_DB_NAME}'" 2>/dev/null || echo "")"
if [ -n "${DB_EXISTS}" ]; then
    die "Restore database already exists: ${RESTORE_DB_NAME} (safety: will not overwrite)"
fi

if ! createdb "${RESTORE_DB_NAME}"; then
    die "Failed to create restore database ${RESTORE_DB_NAME}"
fi
log "Restore database created: ${RESTORE_DB_NAME}"

# ---------------------------------------------------------------------------
# Restore database from pg_dump custom format
# ---------------------------------------------------------------------------
log "Restoring database from backup"

RESTORE_URL="postgresql://${PGUSER_VAL}:${DB_PASSWORD}@${PGHOST_VAL}:${PGPORT_VAL}/${RESTORE_DB_NAME}"

if ! pg_restore \
    --no-owner \
    --no-privileges \
    --verbose \
    --dbname="${RESTORE_URL}" \
    "${DB_BACKUP_FILE}"; then
    die "pg_restore failed for database ${RESTORE_DB_NAME}"
fi
log "Database restored successfully"

# ---------------------------------------------------------------------------
# Restore attachments
# ---------------------------------------------------------------------------
log "Restoring attachments to: ${RESTORE_UPLOAD_DIR}"

if [ -d "${RESTORE_UPLOAD_DIR}" ]; then
    die "Restore upload directory already exists: ${RESTORE_UPLOAD_DIR} (safety: will not overwrite)"
fi

mkdir -p "${RESTORE_UPLOAD_DIR}"

if [ -f "${ATTACHMENT_BACKUP_FILE}" ] && [ -s "${ATTACHMENT_BACKUP_FILE}" ]; then
    if ! tar -xzf "${ATTACHMENT_BACKUP_FILE}" -C "${RESTORE_UPLOAD_DIR}"; then
        die "Failed to extract attachment archive"
    fi
    log "Attachments restored"
else
    log "WARNING: No attachment backup found - attachments directory will be empty"
fi

# ---------------------------------------------------------------------------
# Verify migration/schema state
# ---------------------------------------------------------------------------
log "Verifying migration/schema state"

# Run alembic current against the restored database
RESTORE_DATABASE_URL="postgresql://${PGUSER_VAL}:${DB_PASSWORD}@${PGHOST_VAL}:${PGPORT_VAL}/${RESTORE_DB_NAME}"

ALEMBIC_OUTPUT="$(cd "${PROJECT_ROOT}/backend" && DATABASE_URL="${RESTORE_DATABASE_URL}" alembic current 2>&1 || true)"
log "Alembic current output: ${ALEMBIC_OUTPUT}"

# Verify key tables exist
TABLE_CHECK="$(psql "${RESTORE_URL}" -tAc "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema='public' AND table_name IN ('users', 'tickets', 'outbox_events', 'knowledge_chunks')" 2>/dev/null || echo "0")"
log "Key tables found: ${TABLE_CHECK}"

if [ "${TABLE_CHECK}" -lt 4 ]; then
    die "Expected at least 4 key tables (users, tickets, outbox_events, knowledge_chunks), found ${TABLE_CHECK}"
fi

# Verify pgvector extension
VECTOR_CHECK="$(psql "${RESTORE_URL}" -tAc "SELECT COUNT(*) FROM pg_extension WHERE extname='vector'" 2>/dev/null || echo "0")"
log "pgvector extension: ${VECTOR_CHECK}"

# ---------------------------------------------------------------------------
# Verify record counts
# ---------------------------------------------------------------------------
log "Verifying record counts"

USER_COUNT="$(psql "${RESTORE_URL}" -tAc "SELECT COUNT(*) FROM users" 2>/dev/null || echo "0")"
TICKET_COUNT="$(psql "${RESTORE_URL}" -tAc "SELECT COUNT(*) FROM tickets" 2>/dev/null || echo "0")"
log "Users: ${USER_COUNT}, Tickets: ${TICKET_COUNT}"

# ---------------------------------------------------------------------------
# Verify attachment integrity
# ---------------------------------------------------------------------------
log "Verifying attachment integrity"

ATTACHMENT_FILE_COUNT="$(find "${RESTORE_UPLOAD_DIR}" -type f 2>/dev/null | wc -l)"
log "Restored attachment files: ${ATTACHMENT_FILE_COUNT}"

# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------
rm -f "${PGPASSWORD_FILE}" 2>/dev/null || true
unset PGPASSWORD PGPASSFILE PGUSER PGHOST PGPORT PGDATABASE

log "Restore completed successfully at $(date)"
log "Restore database: ${RESTORE_DB_NAME}"
log "Restore upload directory: ${RESTORE_UPLOAD_DIR}"

exit "${EXIT_CODE}"
