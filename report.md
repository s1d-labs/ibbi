# IBBI insolvency scrape: report

28 Oct 2026; documents, bucket copy and database added 30 Oct 2026. Family `ibbi` of the s1d-labs scrape pool. Goal: a list of companies in, or through, insolvency in India
(CIRP, liquidation, voluntary liquidation, pre-pack), keyed by CIN, to check against firms winning public contracts.

## Summary

- **Done:** full crawl of ibbi.gov.in run from an Indian VPS. **6,398 companies** with CIN, insolvency commencement
  dates, professionals, public announcements and court orders, plus **14,984 public announcements**. 0 failed pages.
- **Documents:** every linked document is downloaded: **44,973 files, 48.5 GB** (announcement files, order PDFs, claims
  summary pages). 23 links are dead on IBBI's side.
- **Stored:** everything is in the bucket at `from-box/ibbi/data/` (checked file by file, path and size, against the box copy
  before the documents were deleted from the box on 30 Oct). [data/](data/) on the box keeps the small files (43 MB).
  Documents come back with `mybucket get -r from-box/ibbi/data/docs/ data/docs/`. Loaded into Postgres `ws_ansh`, schema `ibbi` (so in Metabase as "Workspace: ansh").
- **In this repo:** the data is in [data/](data/) (git-ignored). The scraper code is ready for the pool, but nothing is
  committed, pushed or registered on the hub yet.
- **Biggest gap:** about **5,400 companies appear only by name** (in announcements) with no CIN. That's mostly voluntary
  liquidations and older CIRPs that aren't on IBBI's claims list.
- **Biggest risk:** ibbi.gov.in refuses connections from outside India. Whether GitHub Actions runners (the pool) can
  reach it is untested. If they can't, crawls have to run from an Indian box with `standalone.py`.

## What we have

### Data files: [data/](data/)

| File | What | Records | Size |
|---|---|---|---|
| [ibbi-debtors.jsonl](data/ibbi-debtors.jsonl) | one line per company: `{"record_id": CIN, "data": {...}}` | 6,398 | 16.7 MB |
| [ibbi-announcements.jsonl](data/ibbi-announcements.jsonl) | one line per public announcement: `{"record_id": hash, "data": {...}}` | 14,984 | 6.5 MB |
| [stats.json](data/stats.json) | all the counts in this report, as computed from the two files | | 4 KB |
| [debtors-tab-failures.jsonl](data/debtors-tab-failures.jsonl) | debtor tabs that failed during the crawl (all 11 re-fetched successfully afterwards) | 11 | 2 KB |
| [debtors-run.log](data/debtors-run.log), [announcements-run.log](data/announcements-run.log) | crawl logs: per page, records and running request counters | | |
| [SHA256SUMS](data/SHA256SUMS) | checksums of the two JSONL files, failures and stats (current versions) | | |
| [ibbi-export-2026-10-28.tgz](data/ibbi-export-2026-10-28.tgz) | the original 28 Oct export from the VPS, **before** the 30 Oct link fix (see below); kept for reference | | 4.2 MB |
| `docs/` (**bucket only**) | the documents, at their path on ibbi.gov.in (`uploads/order/…`, `webadmin/pdf/announcement/…`, `claims/front-claim-details/<id>.html.gz`) | 44,973 files | 48.5 GB |
| [docs/manifest.jsonl](data/docs/manifest.jsonl) | one line per download: url, kind, priority, HTTP status, path, bytes, sha256, content type | 44,996 URLs | |
| [docs/docs.log](data/docs/docs.log) | download log | | |

Everything above is in the bucket under `from-box/ibbi/data/` (same paths); the documents are no longer on the box. The raw HTML of every list
and tab page fetched (377 MB) stays on the VPS. See [Index → VPS](#vps-8776191550).

### Documents

| Kind | Links | Downloaded | Dead (404 at IBBI) | Size as served | Notes |
|---|---|---|---|---|---|
| Announcement files (Form A etc.) | 14,982 | 14,971 | 11 | 20.3 GB | 152 are images or .docx, the rest PDF |
| Order PDFs (NCLT, NCLAT, SC, HC) | 22,766 | 22,755 | 11 | 28.0 GB | |
| Claims summary pages | 7,248 | 7,247 | 1 | 0.8 GB | creditors' claims per process; stored as `.html.gz` |
| **All** | **44,996** | **44,973** | **23** | **49.2 GB** | 48.5 GB on disk (claims pages compressed); 0 download errors |

Form A test on 150 downloaded announcement PDFs: 57% are scans with no text layer (need OCR), 22% have text with a
CIN, 21% have text but no CIN in the usual format.

### Database: Postgres `ws_ansh`, schema `ibbi`

Loaded by [db/load.sh](db/load.sh) (schema in [db/schema.sql](db/schema.sql), upserts in [db/load.sql](db/load.sql)). Re-running it
updates rows in place: parents on their primary key; a parent's child rows are replaced.

| Table | Rows | Primary key | What |
|---|---|---|---|
| `ibbi.debtors` | 6,398 | `cin` | one row per company |
| `ibbi.debtor_claims` | 7,875 | `cin, seq` | rows on the claims list (1,477 companies have two) |
| `ibbi.debtor_processes` | 6,790 | `cin, seq` | each process with its `icd` |
| `ibbi.debtor_professionals` | 16,848 | `cin, process_seq, seq` | IRP / RP / liquidator per process |
| `ibbi.debtor_announcements` | 9,327 | `cin, seq` | the company's public announcements |
| `ibbi.debtor_orders` | 22,777 | `cin, seq` | court orders with outcome in `remarks` |
| `ibbi.announcements` | 14,984 | `id` | the site-wide announcements list (names only) |
| `ibbi.docs` | 44,996 | `url` | one row per document URL: status, bytes, sha256, `bucket_key`, `in_bucket` (44,973 true) |

Joins: `debtor_orders.pdf`, `debtor_announcements.pdf` and `announcements.pdf` = `docs.url`;
`debtor_claims.claims_url` = `docs.url`. Only the site's empty links (9 rows, e.g. a bare `https://ibbi.gov.in/`) have no
`docs` row.

### Coverage

| | Count | Notes |
|---|---|---|
| Companies on IBBI's claims list | **6,398** of ~6,401 | 3 missed: the site's paging repeats tied rows (see gaps) |
| … with a 21-character CIN | 6,296 | 6 of them contain the letter O for zero, as written on IBBI |
| … LLPs (LLPIN, e.g. `AAD-1074`) | 101 | plus 1 odd id (`C017903`) |
| … listed twice (CIRP row, then Liquidation row) | 1,477 | both rows kept in `claims_list` |
| … with an insolvency commencement date (ICD) | 6,386 | the other 11: IBBI shows "assignment not approved yet" |
| … with more than one process | 361 | e.g. a CIRP then a liquidation |
| … with public announcements / court orders | 6,317 / 6,328 | 9,327 announcements, 22,777 orders |
| First ICD by year | 2017: 273 · 2018: 537 · 2019: 1,169 · 2020: 483 · 2021: 611 · 2022: 866 · 2023: 808 · 2024: 663 · 2025: 529 · 2026: 446 | one 2001 date is a data-entry error on IBBI |
| Public announcements | **14,984** | 9,223 CIRP · 3,010 liquidation · 2,735 voluntary liquidation · 16 pre-pack |
| … dated | 14,913, from 2017-01-19 to 2026-10-27 | 71 undated (`01-01-1970` on IBBI) |
| … whose company name matches a debtor's name | 9,156 | the rest are name-only, see gaps |

Current process, from each company's details tab (`process_initiated`): 3,528 CIRP · 2,802 liquidation ·
48 voluntary liquidation · 8 pre-pack (PPIRP) · 12 not shown.

Outcomes visible in the orders. These are rough keyword counts on `remarks`/`subject`; they're not a status field yet:
922 companies with a resolution plan approved · 2,540 with a liquidation order · 838 withdrawn (incl. section 12A) ·
1,722 dismissed, closed or dissolved.

### Record fields

**`ibbi-debtors.jsonl`** (`record_id` = CIN or LLPIN)

| Field | From | Meaning |
|---|---|---|
| `cin`, `name` | claims list | company id and name as IBBI lists them |
| `claims_list[]` | claims list | one entry per row on the list: `process` (CIRP / Liquidation), `professional` (IRP, RP or liquidator), `latest_claim_date`, `claims_url`, `list_page` |
| `process_initiated` | Details tab | current process: CIRP, LIQUIDATOR, Voluntary Liquidation, PPIRP |
| `applicant` | Details tab | who applied (financial creditor, operational creditor, the company itself) |
| `sector` | Details tab | always empty on IBBI |
| `processes[]` | Details tab | per process: `icd` (insolvency commencement date) and `professionals[]` (`name`, `registration_no`, `role`: IRP, RP, Liquidator, …). A liquidation that follows a CIRP repeats the CIRP's ICD |
| `assignment_not_approved` | Details tab | present (true) when IBBI hasn't approved the professional's assignment yet; no details then |
| `announcements[]` | Public Announcement tab | `date`, `last_date_of_submission`, `type`, `applicant`, `professional`, `professional_address`, `pdf`, `remarks` |
| `orders[]` | Orders tab | `date`, `court` (NCLT, NCLAT, SUPREME COURT, HIGH COURTS, …), `bench`, `subject` (includes case numbers), `remarks` (outcome, free text: ADMITTED, LIQUIDATION, Approval of Resolution Plan, WITHDRAWN, DISMISSED, Dissolution, …), `pdf` |
| `incomplete` | crawler | tabs that didn't load (none in this export) |

**`ibbi-announcements.jsonl`** (`record_id` = hash of PDF link + company name)

`type`, `date`, `last_date_of_submission`, `corporate_debtor` (name only, no CIN), `applicant`, `professional`, `pdf`
(157 link an image/.docx or nothing instead of a PDF), `remarks`.

Dates everywhere are ISO `YYYY-MM-DD`; IBBI's `01-01-1970` placeholder is `null`.

## What we don't have

| Gap | Size | Why | Fix (see next steps) |
|---|---|---|---|
| CIN for name-only companies | ~5,366 distinct names in announcements, not on the claims list (mostly voluntary liquidations; ~2,800 CIRP announcements) | the announcements list doesn't show CIN; the claims list only has companies with claims filed | Form A PDFs (they state the CIN), or IBBI's CIN/name search, or MCA master data |
| A clean status per company (ongoing / resolved / liquidated / withdrawn / dissolved, with dates) | all | order `remarks` are free text with ~100 spellings | normalise remarks into a status timeline |
| 3 companies on the claims list | 3 | tied sort keys make the site's pages overlap; it ignores other sort orders | walk the list split by `under_process=CIRP` / `Liquidation` (recovers them) |
| ~8 announcements | ~8 of 14,992 rows | same paging overlap | re-run the announcements pass (750 requests) |
| Text of the documents | 44,973 files, downloaded | 57% of Form As are scans | OCR, then pull CIN, dates and amounts |
| Other IBBI lists | NCLT orders list (~31k), liquidation auction notices (~9.7k), Form G / resolution plan invitations, individual and personal-guarantor insolvency, IP register | out of this first scope | add as projects if needed |
| The pool (hub) path | | not committed/pushed; `setup` workflow not run; GitHub runners' access to IBBI untested | next steps 1–2 |
| Refresh | | one-off snapshot of 28 Oct 2026 | scheduled re-runs |

## Next steps

1. **Commit and push** (nothing is committed yet), then watch the **check** workflow. It fetches 2 real announcement pages
   from a GitHub runner, so it shows whether the pool can reach ibbi.gov.in.
2. **If runners can reach IBBI:** run the **setup** workflow to register `ibbi-debtors` and `ibbi-announcements` on the hub.
   **If not:** keep crawling from an Indian box with `standalone.py` (or ask the hub owner about a runner in India), and
   take the projects out of the pool so they don't sit failing their health check.
3. **CINs for name-only companies:** their Form A files are downloaded (`ibbi.docs` priority 0 and 1). OCR the scanned
   ones (57%), pull the CIN, and join announcements to debtors by CIN, not by name.
4. **Status timeline:** map order remarks to states with dates (admitted → CIRP; liquidation order → liquidation;
   resolution plan approved → resolved; withdrawn/dismissed → ended; dissolution → dissolved). This answers "was the firm
   in insolvency on the award date?"
5. **Join with procurement data** (contract winners) on CIN first, then normalised name. Flag awards made between ICD and
   resolution, liquidation or dissolution.
6. **Refresh weekly:** new announcements land on the last pages (oldest-first order). The claims list is sorted by latest
   claim date, so its first pages carry the companies that changed. Re-run the full debtors crawl monthly (~2.3 h).
7. **Close the small gaps:** the 3 missing companies via the split lists; re-run announcements.
8. **Housekeeping:** rotate the VPS root password (it was pasted in chat), delete the copy in this session's scratchpad,
   and remove the test copy at `/tmp/ibbi-check` on the VPS.

## How this was run

| Step | Result |
|---|---|
| Parsers written against IBBI pages saved by Common Crawl (Aug–Sep 2026), since this dev box and Anthropic's fetcher can't reach IBBI | 10 tests on saved pages |
| `scrape-check` against a local mock of the site, then against live IBBI from the VPS | 0 FAIL, both projects; reruns keep record ids |
| Announcements: `standalone.py ibbi-announcements 2` on the VPS | 750 pages (+30 past the end), ~7 min in all, 0 failed |
| Debtors: `standalone.py ibbi-debtors 3` | 158 pages (+12 past the end), 19,448 requests in 136 min (~2.4 req/s over 3 workers, each ≥1 s apart), 0 failed |
| Documents: `fetch_docs.py docs 3` on the VPS, pulled here and removed there as they arrived | 44,910 files, 49.1 GB in 6.2 h, 0 errors |
| Link fix (30 Oct): 63 document links were HTML-escaped (`C &amp; C`) and so skipped or 404; parser fixed, JSONL corrected, the 63 fetched | 63 files, 0 errors; 2 announcement ids changed |
| Bucket: compared every file (path + size) with `from-box/ibbi/data/`, synced the 9,470 + 67 that were missing or changed | 44,983 files, 48,533,181,072 bytes, identical |
| Retry of debtors with a missing tab (7 "assignment not approved yet", 4 transient) | 11 retried, 11 complete |

Bugs found and fixed on the way: the PDF links of older announcements were unquoted with spaces, which cut ~2,400
announcements down to ~80 shared ids (re-parsed from raw pages, no re-fetch needed). IBBI's "assignment not approved
yet" page was treated as a failure. A company listed under both CIRP and Liquidation lost one of its rows. And
`standalone.py` first ran without the per-request delay: about 250 fast requests before I stopped it (the site
answered all of them).

## Index

### Repo ([/home/ansh/ibbi](.))

| Path | What |
|---|---|
| [crawl.py](crawl.py) | the `crawl` task: parsers (`parse_debtor_list`, `parse_inner`, `parse_debtor_announcements`, `parse_orders`, `parse_announcements`), fetching, and the hub loop; `python crawl.py --local <url> [n]` |
| [fetch_docs.py](fetch_docs.py) | downloads every linked document and claims page; resumable from the manifest; `python fetch_docs.py [out] [workers]` |
| [db/](db/) | `schema.sql`, `load.sql`, `load.sh`: the Postgres tables and loader |
| [standalone.py](standalone.py) | whole project without the hub: resumable, retries, merges a company's two list rows; `python standalone.py <project> [workers] [out]` |
| [family.py](family.py) | projects `ibbi-debtors` (170 items) and `ibbi-announcements` (780 items), env, 4 workers each, health check (`public-announcement?page=1`, expects "Type of PA") |
| [setup_family.py](setup_family.py) | registers projects, pool entries, probe, queues (run by the **setup** workflow) |
| [scrape.json](scrape.json) | family `ibbi`, task `crawl` |
| [requirements.txt](requirements.txt) | requests, beautifulsoup4 |
| [.github/workflows/check.yml](.github/workflows/check.yml) | on push: tests, then scrape-check on 2 announcement pages; on manual run, also 1 debtors page |
| [.github/workflows/setup.yml](.github/workflows/setup.yml) | applies `family.py` to the hub (manual) |
| [README.md](README.md) | projects, record fields, how to run, site quirks |
| [CLAUDE.md](CLAUDE.md) | the pool's generic scraper guide (unchanged) |
| [report.md](report.md) | this report |
| [data/](data/) | the export (above); git-ignored |

### Test fixtures: [tests/pages/](tests/pages/) (used by [tests/test_parse.py](tests/test_parse.py); [tests/test_fetch_docs.py](tests/test_fetch_docs.py) tests the downloader's link handling)

| File | Layout it covers |
|---|---|
| [debtor-list.html](tests/pages/debtor-list.html) | claims list page (50 companies, CIRP and Liquidation, LLPINs) |
| [inner-process-two-processes.html](tests/pages/inner-process-two-processes.html) | details tab with two processes |
| [inner-process-not-approved.html](tests/pages/inner-process-not-approved.html) | details tab: "assignment not approved yet" |
| [pub-process.html](tests/pages/pub-process.html), [pub-process-none.html](tests/pages/pub-process-none.html) | a company's announcements; none |
| [order-process.html](tests/pages/order-process.html) | a company's orders (resolution plan approved) |
| [announcements-asc.html](tests/pages/announcements-asc.html) | announcements, oldest first (undated rows) |
| [announcements-search.html](tests/pages/announcements-search.html) | announcements search result |
| [announcements-old-unquoted.html](tests/pages/announcements-old-unquoted.html) | 2018 rows with unquoted PDF links |

### Bucket and database

| Where | What |
|---|---|
| bucket `s1d-labs-ansh`, `from-box/ibbi/data/` | the full dataset incl. `docs/` (44,983 files, 48.5 GB); the only copy of the documents |
| Postgres `ws_ansh`, schema `ibbi` | the 8 tables above; Metabase "Workspace: ansh" |

### VPS (87.76.191.50)

| Path | What |
|---|---|
| `/root/ibbi-run/` | the code as run, with its own `.venv` |
| `/root/ibbi-run/out/ibbi-debtors/items/*.jsonl`, `.../ibbi-announcements/items/*.jsonl` | records per queue item (what `standalone.py` resumes from) |
| `/root/ibbi-run/out/*/raw/*.json.gz` | raw HTML of every page fetched, `{url: html}` per item: 359 MB debtors, 18 MB announcements |
| `/root/ibbi-run/out/ibbi-debtors.jsonl`, `ibbi-announcements.jsonl` | the merged outputs (same as [data/](data/)) |
| `/root/ibbi-run/export/`, `/root/ibbi-export-2026-10-28.tgz` | what was shipped here |
| `/root/ibbi-run/stats.py`, `stats.json` | the script behind this report's numbers |
| `/tmp/ibbi-check/` | earlier test copy (scrape-check runs); safe to delete |
