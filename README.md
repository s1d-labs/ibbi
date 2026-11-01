# ibbi

Scrapers for the s1d-labs pool that collect the [Insolvency and Bankruptcy Board of India](https://ibbi.gov.in) records of
companies in insolvency: corporate insolvency resolution (CIRP), liquidation, voluntary liquidation and pre-pack. These
records are what's needed to check which firms winning public contracts are in, or have been through, insolvency.

## Projects

| Project | Queue item | Record (id) | What's in it |
|---|---|---|---|
| `ibbi-debtors` | one page of [claims/claim-process](https://ibbi.gov.in/claims/claim-process) (50 debtors) | company (CIN, or LLPIN for LLPs) | name; `claims_list`: its rows on the list (process CIRP / Liquidation, IRP/RP/liquidator, latest claim date); from the debtor's tabs: process initiated, applicant, each process's **insolvency commencement date (ICD)** and professionals, its public announcements, and its NCLT/NCLAT/Supreme Court orders with the outcome (`ADMITTED`, `LIQUIDATION`, `Approval of Resolution Plan`, `WITHDRAWN`, `DISMISSED`, ...) |
| `ibbi-announcements` | one page of [public-announcement](https://ibbi.gov.in/public-announcement), oldest first (20 rows) | announcement (hash of its PDF link and debtor) | type, date, last date for claims, corporate debtor (name only), applicant, insolvency professional, PDF link |

`ibbi-debtors` is the one to join on: it has the CIN. `ibbi-announcements` adds the announcements of companies that never
reached the claims list (many voluntary liquidations and pre-packs), matched by name.

A company that went from CIRP to liquidation is on the claims list twice, once per process (about 1,460 of the ~6,400
companies in Oct 2026), usually on different pages. Its record is the same either way (id = CIN; the tabs cover every
process), but `claims_list` holds only the row of the page stored last on the hub; `standalone.py` keeps both.

Dates are ISO (`2023-12-21`); the site's `01-01-1970` placeholder becomes `null`. Raw pages of each item are kept in the
family's bucket at `<project>/raw/<item key>.json.gz` (`{url: html}`), so the records can be re-parsed without fetching again.

## Running

- `python -m pytest tests`: parsers on saved pages (`tests/pages`, from Common Crawl, Aug 2026).
- `python crawl.py --local <url> [max debtors]`: one list page, no hub; e.g.
  `python crawl.py --local "https://ibbi.gov.in/claims/claim-process?page=1" 2` fetches the list and the tabs of 2 debtors.
- `scrape-check --items 2`: setup and a task against a local stand-in hub (the **check** workflow runs it on every push).
- `python standalone.py <project> [workers] [out]`: a whole project without the hub, e.g. from a box in India; resumable,
  writes `out/<project>.jsonl` (see the docstring).
- `python fetch_docs.py [out] [workers]`: after `standalone.py`, downloads every linked document (announcement files, order
  PDFs) and each claims summary page, most useful first; resumable from `<out>/manifest.jsonl`.
- `db/load.sh [data dir]`: loads the JSONL and the docs manifest into Postgres (`ws_ansh`, schema `ibbi`: `debtors` with
  `debtor_claims`, `debtor_processes`, `debtor_professionals`, `debtor_announcements`, `debtor_orders`; `announcements`;
  `docs` with each file's bucket key). Upserts, so it can be re-run; prints row counts.
- After changing `family.py`: Actions → **setup** → Run workflow.

## Notes

- The lists grow. `DEBTOR_PAGES` / `ANNOUNCEMENT_PAGES` in `family.py` leave some headroom over the site's last page;
  when the site passes them, raise them and run setup again (existing items are kept). Pages past the end finish with 0 records.
- Both lists sort on a column with ties (latest claim date; announcement date) and the site ignores other `sort` values, so a
  tied row can show on two pages and another on neither. Measured in Oct 2026: 3 of ~6,400 debtors and ~8 of ~15,000
  announcements per pass. New rows also shift pages while a crawl runs (an undated announcement, `01-01-1970` on the site,
  sorts first and moves every page by a row). A second pass later fills the gaps; an announcements pass is only ~750 requests.
- Requests are sequential, at least 1 s apart, and at most 4 workers per project (8 on ibbi.gov.in in all).
- Older announcements link their PDF unquoted with spaces (`href=https://.../Form A- Name_2018-11-27 11:17:10.pdf`); the
  parser quotes those before parsing. ~150 announcements link an image or .docx instead, and 5 have an empty link on the site.
- ibbi.gov.in refuses connections from some networks outside India (it answered from an Indian VPS, but timed out from a
  dev box elsewhere and refused Anthropic's fetcher). The health check (`ibbi:ibbi.gov.in`) holds the work while the hub can't reach it; check
  scrape.s1d.me → Runs (`http_error`) after the first runs.
