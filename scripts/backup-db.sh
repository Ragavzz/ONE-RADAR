#!/usr/bin/env bash
# ==============================================================================
# One Radar - PostgreSQL Automated Backup & Retention Script (BCP03 & BCP05)
# 
# Controls Addressed:
# - BCP03: Scheduled backup (Daily kept 35 days, monthly kept 1 year)
# - BCP04: RPO (< 24h) and RTO (< 8h) compliance
# - BCP05: Quarterly backup restore test & verification logging
# ==============================================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${PROJECT_ROOT}"

# Load DB environment variables safely if .env exists
if [ -f "${PROJECT_ROOT}/.env" ]; then
    while IFS='=' read -r key value || [ -n "$key" ]; do
        # Ignore comments and empty lines
        [[ "$key" =~ ^[[:space:]]*# ]] && continue
        [[ -z "$key" ]] && continue
        key="$(echo "$key" | tr -d '[:space:]')"
        # Strip leading/trailing quotes if present
        value="$(echo "$value" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//' -e 's/^"//' -e 's/"$//' -e "s/^'//" -e "s/'$//")"
        if [ "$key" = "POSTGRES_DB" ]; then
            POSTGRES_DB="$value"
        elif [ "$key" = "POSTGRES_USER" ]; then
            POSTGRES_USER="$value"
        fi
    done < "${PROJECT_ROOT}/.env"
fi

DB_NAME="${POSTGRES_DB:-tidy_files}"
DB_USER="${POSTGRES_USER:-tidy}"
TIMESTAMP="$(date +"%Y%m%d_%H%M%S")"
DATE_DAY="$(date +"%d")"

BACKUP_ROOT="${PROJECT_ROOT}/backups"
DAILY_DIR="${BACKUP_ROOT}/daily"
MONTHLY_DIR="${BACKUP_ROOT}/monthly"
LOG_FILE="${BACKUP_ROOT}/backup_operations.log"

mkdir -p "${DAILY_DIR}" "${MONTHLY_DIR}"

log() {
    local msg="[$(date +"%Y-%m-%d %H:%M:%S")] $1"
    echo "$msg"
    echo "$msg" >> "${LOG_FILE}"
}

IS_MONTHLY=false
DO_VERIFY=false

for arg in "$@"; do
    case "$arg" in
        --monthly)
            IS_MONTHLY=true
            ;;
        --verify|--test-restore)
            DO_VERIFY=true
            ;;
        --help|-h)
            echo "Usage: $0 [--monthly] [--verify|--test-restore]"
            echo "  --monthly       Force archive to monthly directory (kept 1 year)"
            echo "  --verify        Run test restore into temporary database to verify integrity (BCP05)"
            exit 0
            ;;
    esac
done

# If today is the 1st of the month, auto-flag monthly
if [ "${DATE_DAY}" = "01" ]; then
    IS_MONTHLY=true
fi

DAILY_FILE="${DAILY_DIR}/one_radar_backup_${TIMESTAMP}.sql.gz"

log "Starting database backup for '${DB_NAME}' (user: ${DB_USER})..."

# 1. Execute pg_dump via docker compose
if docker compose exec -T db pg_dump -U "${DB_USER}" "${DB_NAME}" | gzip -9 > "${DAILY_FILE}"; then
    BACKUP_SIZE="$(du -h "${DAILY_FILE}" | cut -f1)"
    log "Daily backup successfully created: ${DAILY_FILE} (${BACKUP_SIZE})"
else
    log "ERROR: pg_dump failed!"
    exit 1
fi

# 2. Monthly copy if flagged
if [ "${IS_MONTHLY}" = true ]; then
    MONTHLY_FILE="${MONTHLY_DIR}/one_radar_monthly_${TIMESTAMP}.sql.gz"
    cp "${DAILY_FILE}" "${MONTHLY_FILE}"
    log "Monthly archive backup created: ${MONTHLY_FILE}"
fi

# 3. Enforce Retention Policies (BCP03)
# - Daily backups: retain 35 days
log "Enforcing daily backup retention (35 days)..."
DELETED_DAILY=$(find "${DAILY_DIR}" -type f -name "one_radar_backup_*.sql.gz" -mtime +35 -print -delete | wc -l)
log "Pruned ${DELETED_DAILY} daily backup(s) older than 35 days."

# - Monthly backups: retain 365 days (1 year)
log "Enforcing monthly backup retention (365 days)..."
DELETED_MONTHLY=$(find "${MONTHLY_DIR}" -type f -name "one_radar_monthly_*.sql.gz" -mtime +365 -print -delete | wc -l)
log "Pruned ${DELETED_MONTHLY} monthly backup(s) older than 365 days."

# 4. Optional BCP05 Automated Restore Drill Verification
if [ "${DO_VERIFY}" = true ]; then
    log "--- Starting BCP05 Automated Restore Verification Drill ---"
    
    # Check gzip integrity
    if gzip -t "${DAILY_FILE}"; then
        log "Gzip archive integrity check: PASSED"
    else
        log "ERROR: Gzip archive integrity check: FAILED"
        exit 1
    fi
    
    TEST_DB="test_restore_${TIMESTAMP}"
    log "Creating temporary test database: ${TEST_DB}..."
    docker compose exec -T db psql -U "${DB_USER}" -d "${DB_NAME}" -c "CREATE DATABASE ${TEST_DB};" > /dev/null
    
    log "Restoring snapshot into ${TEST_DB}..."
    if gunzip -c "${DAILY_FILE}" | docker compose exec -T db psql -U "${DB_USER}" -d "${TEST_DB}" > /dev/null 2>&1; then
        TABLE_COUNT=$(docker compose exec -T db psql -U "${DB_USER}" -d "${TEST_DB}" -t -c "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public';")
        TABLE_COUNT="$(echo "${TABLE_COUNT}" | tr -d '[:space:]')"
        log "Restore Drill PASSED. Restored public tables count: ${TABLE_COUNT}"
    else
        log "ERROR: Restore Drill FAILED!"
        docker compose exec -T db psql -U "${DB_USER}" -d "${DB_NAME}" -c "DROP DATABASE IF EXISTS ${TEST_DB};" > /dev/null || true
        exit 1
    fi
    
    log "Cleaning up temporary test database ${TEST_DB}..."
    docker compose exec -T db psql -U "${DB_USER}" -d "${DB_NAME}" -c "DROP DATABASE ${TEST_DB};" > /dev/null
    log "BCP05 Quarterly Restore Drill: COMPLETED & VERIFIED"
fi

log "Backup operation finished successfully."
