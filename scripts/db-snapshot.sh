#!/usr/bin/env bash
# Prints row counts of every table in both databases (used to prove seed idempotency and persistence).
set -euo pipefail
export MSYS_NO_PATHCONV=1
cd "$(dirname "$0")/.."
C="docker compose --env-file .env.docker"
SQL="SELECT table_name || '|' || (xpath('/row/c/text()', query_to_xml(format('select count(*) as c from %I', table_name), false, true, '')))[1]::text
     FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE' AND table_name <> 'flyway_schema_history' ORDER BY table_name;"
for svc in central-identity-db lms-db; do
  echo "## $svc"
  $C exec -T "$svc" sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At' <<< "$SQL"
done
