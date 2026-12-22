#!/bin/bash
# Load data/ into Postgres (default ws_ansh, schema ibbi) and print row counts. Re-runnable: rows are upserted.
#   db/load.sh [data dir]        DB=other_db db/load.sh
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
data=$(cd "${1:-$here/../data}" && pwd)
db=${DB:-ws_ansh}
prefix=from-box/ibbi/data/docs/
bucket=$(mktemp --suffix .jsonl)
trap 'rm -f "$bucket"' EXIT

# What the bucket holds under docs/, for ibbi.docs.in_bucket ("date time size key"; keys may contain spaces).
mybucket ls -r "$prefix" | python3 -c '
import json, sys
for line in sys.stdin:
    p = line.rstrip("\n").split(None, 3)
    if len(p) == 4: print(json.dumps({"key": p[3], "size": int(p[2])}))' > "$bucket"

psql -X -q -v ON_ERROR_STOP=1 -d "$db" -f "$here/schema.sql"
sed -e "s|@DEBTORS@|$data/ibbi-debtors.jsonl|" -e "s|@ANNOUNCEMENTS@|$data/ibbi-announcements.jsonl|" \
    -e "s|@MANIFEST@|$data/docs/manifest.jsonl|" -e "s|@BUCKET@|$bucket|" "$here/load.sql" |
  psql -X -q -v ON_ERROR_STOP=1 -d "$db" -v prefix="$prefix"
psql -X -d "$db" -c "
select 'debtors' as table_name, count(*) as rows from ibbi.debtors
union all select 'debtor_claims', count(*) from ibbi.debtor_claims
union all select 'debtor_processes', count(*) from ibbi.debtor_processes
union all select 'debtor_professionals', count(*) from ibbi.debtor_professionals
union all select 'debtor_announcements', count(*) from ibbi.debtor_announcements
union all select 'debtor_orders', count(*) from ibbi.debtor_orders
union all select 'announcements', count(*) from ibbi.announcements
union all select 'docs', count(*) from ibbi.docs
union all select 'docs in bucket', count(*) from ibbi.docs where in_bucket"
