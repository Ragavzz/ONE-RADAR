# 6A.10 Business Continuity, Backup and Disaster Recovery (BCP)

This document formalizes the Business Continuity Plan (BCP) and Disaster Recovery (DR) procedures for **One Radar** under internal security control standards.

---

## 1. Control Matrix

| ID | Control | Requirement | Implementation in One Radar | Status |
| :--- | :--- | :--- | :--- | :--- |
| **BCP-01** | **Full Export** | Admin can export all records to CSV or JSON at any time. | Single-click JSON full system snapshot in **Settings → Data Management** (`export-all-data`). Module-level CSV exports across Audit Log, Invoices, Collections, CRM, Shipments, Access Reviews, and TDS 26Q. | **Built** |
| **BCP02** | **Version History** | Every published version of the app is kept and can be restored. | Platform Git commit history, tagged release branches, and immutable Docker container tags (`app`, `api`, `proxy`). Instant rollback via `docker compose` or Git checkout. | **Built (Platform)** |
| **BCP03** | **Scheduled Backup** | Daily automatic backup of all data, kept 35 days, plus monthly copies kept 1 year. | Automated script `scripts/backup-db.sh` using `pg_dump` with gzip compression. Daily rolling retention of 35 days and monthly snapshot retention of 365 days (1 year). | **Built (Scripted / Active)** |
| **BCP04** | **Recovery Targets** | Data loss at most 24 hours (RPO); service restored within 8 working hours (RTO). | Formal SLA targets: **RPO ≤ 24 Hours** (guaranteed by daily 24h backup cycle), **RTO ≤ 8 Working Hours** (container recreation + restore tested at &lt; 15 minutes). | **Built / Documented** |
| **BCP05** | **Restore Test** | A restore from backup is tested every quarter and the result recorded. | Automated non-destructive restore drill built into `scripts/backup-db.sh --verify`. Test restores into a scratch database, verifies table counts, and logs results. Tracked as recurring task in **Compliance Desk** (`cm-bcp-01`). | **Built / Verified** |

---

## 2. Backup Execution & Automation (`scripts/backup-db.sh`)

### Automated Execution
Add to system crontab (`crontab -e`) to execute daily at 02:00 AM:
```bash
0 2 * * * cd "/path/to/One_radar_updated" && ./scripts/backup-db.sh >> backups/backup_cron.log 2>&1
```

### Manual Trigger & Restore Verification Drill (BCP05)
```bash
# Run backup with quarterly restore drill validation:
./scripts/backup-db.sh --monthly --verify
```

### Directory Structure & Retention Rules
- **Daily Backups**: `backups/daily/one_radar_backup_YYYYMMDD_HHMMSS.sql.gz` (Auto-purged after 35 days).
- **Monthly Backups**: `backups/monthly/one_radar_monthly_YYYYMMDD_HHMMSS.sql.gz` (Auto-purged after 365 days / 1 year).
- **Operations Log**: `backups/backup_operations.log`

---

## 3. Disaster Recovery (DR) Runbook

In the event of total server loss:
1. Provision target host with Docker and Docker Compose installed.
2. Clone repository: `git clone <repo_url> && cd One_radar_updated`.
3. Copy the latest `.sql.gz` backup from offsite storage to `backups/daily/`.
4. Start database service:
   ```bash
   docker compose up -d db
   ```
5. Restore database:
   ```bash
   gunzip -c backups/daily/one_radar_backup_<timestamp>.sql.gz | docker compose exec -T db psql -U tidy -d tidy_files
   ```
6. Start remaining application services:
   ```bash
   docker compose up -d
   ```
7. Verify health endpoints:
   - App: `http://localhost:3014`
   - API: `http://localhost:3015/health`
   - Reverse Proxy: `https://localhost`

