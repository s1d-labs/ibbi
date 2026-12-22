-- Upsert the crawl's output into schema ibbi. Run by db/load.sh, which fills in the @FILE@ names (psql can't put variables
-- in \copy): debtors, announcements, docs manifest (jsonl), bucket listing (jsonl of {"key", "size"}); and psql var prefix.
-- Parents: insert or update on the primary key. Children of every parent in the file: deleted and inserted again.
\set ON_ERROR_STOP on
begin;

-- JSONL as jsonb rows. CSV mode with control characters for quote/delimiter: a JSON line has neither.
create temp table stage (n bigserial, doc jsonb) on commit drop;

\copy stage (doc) from '@DEBTORS@' with (format csv, quote e'\x01', delimiter e'\x02')
insert into ibbi.debtors as t (cin, name, process_initiated, applicant, sector, assignment_not_approved, incomplete)
select d->>'cin', d->>'name', d->>'process_initiated', d->>'applicant', d->>'sector',
       coalesce((d->>'assignment_not_approved')::boolean, false),
       (select array_agg(x) from jsonb_array_elements_text(d->'incomplete') x)
from (select doc->'data' d from stage) s
on conflict (cin) do update set name = excluded.name, process_initiated = excluded.process_initiated,
    applicant = excluded.applicant, sector = excluded.sector, assignment_not_approved = excluded.assignment_not_approved,
    incomplete = excluded.incomplete, loaded_at = now();
delete from ibbi.debtor_claims where cin in (select doc->>'record_id' from stage);
delete from ibbi.debtor_processes where cin in (select doc->>'record_id' from stage);   -- professionals cascade
delete from ibbi.debtor_announcements where cin in (select doc->>'record_id' from stage);
delete from ibbi.debtor_orders where cin in (select doc->>'record_id' from stage);
insert into ibbi.debtor_claims
select doc->>'record_id', e.n, e.x->>'process', e.x->>'professional', (e.x->>'latest_claim_date')::date,
       e.x->>'claims_url', e.x->>'list_page'
from stage, jsonb_array_elements(doc->'data'->'claims_list') with ordinality e(x, n);
insert into ibbi.debtor_processes
select doc->>'record_id', e.n, (e.x->>'icd')::date
from stage, jsonb_array_elements(coalesce(doc->'data'->'processes', '[]')) with ordinality e(x, n);
insert into ibbi.debtor_professionals
select doc->>'record_id', e.n, p.n, p.x->>'name', p.x->>'registration_no', p.x->>'role'
from stage, jsonb_array_elements(coalesce(doc->'data'->'processes', '[]')) with ordinality e(x, n),
     jsonb_array_elements(e.x->'professionals') with ordinality p(x, n);
insert into ibbi.debtor_announcements
select doc->>'record_id', e.n, (e.x->>'date')::date, (e.x->>'last_date_of_submission')::date, e.x->>'type',
       e.x->>'applicant', e.x->>'professional', e.x->>'professional_address', e.x->>'pdf', e.x->>'remarks'
from stage, jsonb_array_elements(coalesce(doc->'data'->'announcements', '[]')) with ordinality e(x, n);
insert into ibbi.debtor_orders
select doc->>'record_id', e.n, (e.x->>'date')::date, e.x->>'court', e.x->>'bench', e.x->>'subject', e.x->>'remarks', e.x->>'pdf'
from stage, jsonb_array_elements(coalesce(doc->'data'->'orders', '[]')) with ordinality e(x, n);
truncate stage;

\copy stage (doc) from '@ANNOUNCEMENTS@' with (format csv, quote e'\x01', delimiter e'\x02')
insert into ibbi.announcements as t (id, type, date, last_date_of_submission, corporate_debtor, applicant, professional, pdf, remarks)
select doc->>'record_id', d->>'type', (d->>'date')::date, (d->>'last_date_of_submission')::date, d->>'corporate_debtor',
       d->>'applicant', d->>'professional', d->>'pdf', d->>'remarks'
from (select doc, doc->'data' d from stage) s
on conflict (id) do update set type = excluded.type, date = excluded.date,
    last_date_of_submission = excluded.last_date_of_submission, corporate_debtor = excluded.corporate_debtor,
    applicant = excluded.applicant, professional = excluded.professional, pdf = excluded.pdf, remarks = excluded.remarks,
    loaded_at = now();
truncate stage;

-- The manifest has a line per attempt; the last one per URL is the result.
create temp table bucket (key text primary key, size bigint) on commit drop;
\copy stage (doc) from '@BUCKET@' with (format csv, quote e'\x01', delimiter e'\x02')
insert into bucket select doc->>'key', (doc->>'size')::bigint from stage on conflict do nothing;
truncate stage;
\copy stage (doc) from '@MANIFEST@' with (format csv, quote e'\x01', delimiter e'\x02')
insert into ibbi.docs as t (url, kind, priority, status, content_type, path, bytes, sha256, html_instead, error, bucket_key, in_bucket)
select distinct on (doc->>'url')
       doc->>'url', doc->>'kind', (doc->>'priority')::int, (doc->>'status')::int, doc->>'content_type', doc->>'path',
       (doc->>'bytes')::bigint, doc->>'sha256', (doc->>'html_instead')::boolean, doc->>'error',
       case when doc ? 'path' then :'prefix' || (doc->>'path') end,
       case when doc ? 'path' then exists (select 1 from bucket b where b.key = :'prefix' || (doc->>'path')) end
from stage order by doc->>'url', n desc
on conflict (url) do update set kind = excluded.kind, priority = excluded.priority, status = excluded.status,
    content_type = excluded.content_type, path = excluded.path, bytes = excluded.bytes, sha256 = excluded.sha256,
    html_instead = excluded.html_instead, error = excluded.error, bucket_key = excluded.bucket_key,
    in_bucket = excluded.in_bucket, loaded_at = now();

commit;
