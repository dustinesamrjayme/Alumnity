#!/usr/bin/env bash
set -euo pipefail

export PGHOST="${PGHOST:-127.0.0.1}"
export PGPORT="${PGPORT:-5433}"
export PGUSER="${PGUSER:-postgres}"
export PGPASSWORD="${PGPASSWORD:-postgres}"
DB="${1:-alumnity_test}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"

psql -d postgres -v ON_ERROR_STOP=1 -c "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '$DB' AND pid <> pg_backend_pid();" >/dev/null
psql -d postgres -v ON_ERROR_STOP=1 -c "DROP DATABASE IF EXISTS $DB;" >/dev/null
psql -d postgres -v ON_ERROR_STOP=1 -c "CREATE DATABASE $DB;" >/dev/null

psql -d "$DB" -v ON_ERROR_STOP=1 -f "$SCRIPT_DIR/sql/00_shim.sql" >/dev/null
sed -E '/^SET transaction_timeout/d; s/^CREATE SCHEMA (public|analytics);/CREATE SCHEMA IF NOT EXISTS \1;/g' "$ROOT_DIR/schema.sql" | psql -d "$DB" -v ON_ERROR_STOP=1 >/dev/null

# Grant API-role privileges and attach auth.users sign-up trigger (mirrors Supabase setup)
psql -d "$DB" -v ON_ERROR_STOP=1 >/dev/null <<'SQL'
GRANT USAGE ON SCHEMA public, analytics TO anon, authenticated, supabase_auth_admin;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO authenticated;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO anon;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO authenticated, anon;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA public TO authenticated, anon, supabase_auth_admin;
GRANT SELECT ON public.users TO supabase_auth_admin;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();
SQL

psql -d "$DB" -v ON_ERROR_STOP=1 -f "$SCRIPT_DIR/sql/10_seed.sql" >/dev/null
psql -d "$DB" -c "ANALYZE;" >/dev/null
echo "Database '$DB' reset and seeded successfully on $PGHOST:$PGPORT."
