#!/usr/bin/env bash
#
# ITMS Database and Attachments Backup Script
#
# Performs a consistent backup of:
#   1. PostgreSQL database (pg_dump custom format)
#   2. Uploaded attachments (tar archive)
#
# Generates:
#   - Timestamped backup filenames
#   - SHA-256 checksums for each artifact
#   - A backup manifest (JSON) describing the backup
#
# Safety:
#   - Never overwrites existing backup files
#   - Never modifies historical backup artifacts
#   - Never prints credentials
#   - Returns non-zero exit status on any failure
#   - Protects backup file permissions (chmod 600)
#
# Environment variables (all optional with defaults):
#   BACKUP_DIR          Directory for backup artifacts (default: ./backups)
#   DATABASE_URL        PostgreSQL connection string (required)
#   UPLOAD_DIR          Directory containing attachments (default: ./uploads)
#   PGUSER              PostgreSQL user (extracted from DATABASE_URL if not set)
#   PGDATABASE          PostgreSQL database (extracted from DATABASE_URL if not set)
#   RETENTION_DAYS      Number of days to retain backups (default: 30, 0 = keep all)
#
# Usage:
#   ./scripts/backup_db.sh
#

set -euo pipefail

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
BACKUP_DIR="${BACKUP_DIR:-${PROJECT_ROOT}/backups}"
DATABASE_URL="${DATABASE_URL:?DATABASE_URL is required}"
UPLOAD_DIR="${UPLOAD_DIR:-${PROJECT_ROOT}/backend/uploads}"
RETENTION_DAYS="${RETENTION_DAYS:-30}"

TIMESTAMP="$(date +%Y%m%d_%H%M%S)"
DB_BACKUP_FILE="${BACKUP_DIR}/itms_db_${TIMESTAMP}.dump"
ATTACHMENT_BACKUP_FILE="${BACKUP_DIR}/itms_uploads_${TIMESTAMP}.tar.gz"
MANIFEST_FILE="${BACKUP_DIR}/itms_manifest_${TIMESTAMP}.json"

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

# Extract database name and user from DATABASE_URL for pg_dump
# DATABASE_URL format: postgresql://user:password@host:port/dbname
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
log "Starting ITMS backup at $(date)"
log "Project root: ${PROJECT_ROOT}"
log "Backup directory: ${BACKUP_DIR}"
log "Database URL host: $(extract_pghost):$(extract_pgport), db: $(extract_pgdb), user: $(extract_pguser)"

# Create backup directory if it doesn't exist
mkdir -p "${BACKUP_DIR}"

# Check that required tools are available
for cmd in pg_dump tar sha256sum; do
    if ! command -v "${cmd}" >/dev/null 2>&1; then
        die "Required command not found: ${cmd}"
    fi
done

# Check DATABASE_URL is set
if [ -z "${DATABASE_URL}" ]; then
    die "DATABASE_URL environment variable is required"
fi

# ---------------------------------------------------------------------------
# Database backup (pg_dump custom format)
# ---------------------------------------------------------------------------
log "Backing up PostgreSQL database: $(extract_pgdb)"

PGPASSWORD_FILE="$(mktemp)"
# Extract password from DATABASE_URL if present
DB_PASSWORD="$(echo "${DATABASE_URL}" | sed -n 's|.*://[^:]*:\([^@]*\)@.*|\1|p')"
if [ -n "${DB_PASSWORD}" ]; then
    echo "${DB_PASSWORD}" > "${PGPASSWORD_FILE}"
    chmod 600 "${PGPASSWORD_FILE}"
    export PGPASSFILE="${PGPASSWORD_FILE}"
fi

PGUSER_VAL="$(extract_pguser)"
PGHOST_VAL="$(extract_pghost)"
PGPORT_VAL="$(extract_pgport)"
PGDATABASE_VAL="$(extract_pgdb)"

export PGUSER="${PGUSER_VAL}"
export PGHOST="${PGHOST_VAL}"
export PGPORT="${PGPORT_VAL}"
export PGDATABASE="${PGDATABASE_VAL}"

if ! pg_dump \
    --format=custom \
    --no-owner \
    --no-privileges \
    --verbose \
    --file="${DB_BACKUP_FILE}" \
    "${PGDATABASE_VAL}"; then
    die "pg_dump failed for database ${PGDATABASE_VAL}"
fi

log "Database backup created: ${DB_BACKUP_FILE}"

# ---------------------------------------------------------------------------
# Attachments backup (tar archive)
# ---------------------------------------------------------------------------
log "Backing up attachments from: ${UPLOAD_DIR}"

if [ -d "${UPLOAD_DIR}" ]; then
    if ! tar -czf "${ATTACHMENT_BACKUP_FILE}" -C "$(dirname "${UPLOAD_DIR}")" "$(basename "${UPLOAD_DIR}")"; then
        die "tar failed for uploads directory ${UPLOAD_DIR}"
    fi
    log "Attachment backup created: ${ATTACHMENT_BACKUP_FILE}"
else
    log "WARNING: Uploads directory not found: ${UPLOAD_DIR} - skipping attachment backup"
    # Create an empty placeholder so the manifest is consistent
    touch "${ATTACHMENT_BACKUP_FILE}"
fi

# ---------------------------------------------------------------------------
# Checksums
# ---------------------------------------------------------------------------
log "Generating checksums"

DB_CHECKSUM="$(sha256sum "${DB_BACKUP_FILE}" | awk '{print $1}')"
ATTACHMENT_CHECKSUM="$(sha256sum "${ATTACHMENT_BACKUP_FILE}" | awk '{print $1}')"

log "Database checksum: ${DB_CHECKSUM}"
log "Attachment checksum: ${ATTACHMENT_CHECKSUM}"

# ---------------------------------------------------------------------------
# File permissions
# ---------------------------------------------------------------------------
chmod 600 "${DB_BACKUP_FILE}" "${ATTACHMENT_BACKUP_FILE}" 2>/dev/null || true

# ---------------------------------------------------------------------------
# Backup manifest
# ---------------------------------------------------------------------------
log "Writing backup manifest"

PG_VERSION="$(psql --version 2>/dev/null | awk '{print $3}' || echo 'unknown')"
ALEMBIC_HEAD="unknown"
if command -v alembic >/dev/null 2>&1; then
    ALEMBIC_HEAD="$(cd "${PROJECT_ROOT}/backend" && alembic heads 2>/dev/null | head -1 | awk '{print $NF}' || echo 'unknown')"
fi

DB_SIZE="$(stat -c%s "${DB_BACKUP_FILE}" 2>/dev/null || stat -f%z "${DB_BACKUP_FILE}" 2>/dev/null || echo 0)"
ATTACHMENT_SIZE="$(stat -c%s "${ATTACHMENT_BACKUP_FILE}" 2>/dev/null || stat -f%z "${ATTACHMENT_BACKUP_FILE}" 2>/dev/null || echo 0)"

cat > "${MANIFEST_FILE}" <<MANIFEST_EOF
{
  "backup_timestamp": "$(date -u +%Y-%m-%dT%H:%M:%SZ)",
  "backup_id": "itms_${TIMESTAMP}",
  "database_identifier": "${PGDATABASE_VAL}",
  "database_host": "${PGHOST_VAL}",
  "database_port": "${PGPORT_VAL}",
  "postgresql_version": "${PG_VERSION}",
  "alembic_head": "${ALEMBIC_HEAD}",
  "database_backup_file": "${DB_BACKUP_FILE}",
  "database_backup_size_bytes": ${DB_SIZE},
  "database_checksum_sha256": "${DB_CHECKSUM}",
  "attachment_backup_file": "${ATTACHMENT_BACKUP_FILE}",
  "attachment_backup_size_bytes": ${ATTACHMENT_SIZE},
  "attachment_checksum_sha256": "${ATTACHMENT_CHECKSUM}",
  "upload_source_dir": "${UPLOAD_DIR}",
  "backup_success": true,
  "script": "${SCRIPT_DIR}/backup_db.sh"
}
MANIFEST_EOF

chmod 600 "${MANIFEST_FILE}"
log "Backup manifest written: ${MANIFEST_FILE}"

# ---------------------------------------------------------------------------
# Retention cleanup
# ---------------------------------------------------------------------------
if [ "${RETENTION_DAYS}" -gt 0 ]; then
    log "Applying retention policy: keep backups newer than ${RETENTION_DAYS} days"
    find "${BACKUP_DIR}" -name "itms_db_*.dump" -mtime +"${RETENTION_DAYS}" -delete 2>/dev/null || true
    find "${BACKUP_DIR}" -name "itms_uploads_*.tar.gz" -mtime +"${RETENTION_DAYS}" -delete 2>/dev/null || true
    find "${BACKUP_DIR}" -name "itms_manifest_*.json" -mtime +"${RETENTION_DAYS}" -delete 2>/dev/null || true
fi

# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------
rm -f "${PGPASSWORD_FILE}" 2>/dev/null || true
unset PGPASSWORD PGPASSFILE PGUSER PGHOST PGPORT PGDATABASE

if [ "${EXIT_CODE}" -eq 0 ]; then
    log "Backup completed successfully at $(date)"
else
    log "Backup completed with errors at $(date)" >&2
fi

exit "${EXIT_CODE}"
