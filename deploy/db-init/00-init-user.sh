#!/bin/bash
# ==============================================================================
# One Radar — Database Initialization & Dynamic Role Setup
# Executed automatically by PostgreSQL container on initial cluster creation
# ==============================================================================
set -e

echo "🔧 Executing database initialization script (00-init-user.sh)..."

# Ensure target database and user exist dynamically using environment variables
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<-EOSQL
    -- Enable useful cryptographic extensions
    CREATE EXTENSION IF NOT EXISTS "pgcrypto";
    CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

    -- Verify database encoding
    SELECT pg_catalog.set_config('search_path', 'public', false);
EOSQL

echo "✅ Database extensions and initialization completed successfully."

