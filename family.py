"""What this family scrapes: IBBI (Insolvency and Bankruptcy Board of India) records of companies in insolvency, to check
firms that win public contracts against CIRP, liquidation and pre-pack proceedings.

FAMILY must equal the repo name (s1d-labs/<FAMILY>) and the family the hub owner added on scrape.s1d.me/runners.
Each project is one queue of work on one site; `target` is the host it hits (the hub caps workers per target).
"""
import json
from pathlib import Path

FAMILY = json.loads((Path(__file__).parent / "scrape.json").read_text())["family"]
SITE = "https://ibbi.gov.in"

# The lists grow; raise these when the site's last page (the ">>" link) passes them and re-run setup (existing items are kept).
# Pages past the end (HTTP 404) finish as done with 0 records. On 28 Oct 2026: 158 pages of debtors, 750 of announcements.
DEBTOR_PAGES = 170
ANNOUNCEMENT_PAGES = 780

PROJECTS = [
    {
        "name": f"{FAMILY}-debtors",
        "title": "IBBI corporate debtors: CIRP and liquidation, with commencement dates, announcements and orders",
        "task": "crawl",
        "target": "ibbi.gov.in",
        "env": {"SITE": SITE, "LIST": "debtors"},
        "probe": f"{FAMILY}:ibbi.gov.in",
        "max_workers": 4,                        # both projects share ibbi.gov.in: 4 + 4 stays within the family's 8 per target
        "unit_label": "page", "record_label": "company",
        # one item per page of the claims list (50 debtors each, ~151 requests with their tabs)
        "items": [{"key": f"debtors-p{n}", "payload": {"url": f"{SITE}/claims/claim-process?page={n}", "expected": 50}}
                  for n in range(1, DEBTOR_PAGES + 1)],
    },
    {
        "name": f"{FAMILY}-announcements",
        "title": "IBBI public announcements: CIRP, liquidation, voluntary liquidation, pre-pack",
        "task": "crawl",
        "target": "ibbi.gov.in",
        "env": {"SITE": SITE, "LIST": "announcements"},
        "probe": f"{FAMILY}:ibbi.gov.in",
        "max_workers": 4,
        "unit_label": "page", "record_label": "announcement",
        # oldest first, so new announcements land on the last pages instead of shifting every page
        "items": [{"key": f"pa-p{n}", "payload": {"url": f"{SITE}/public-announcement?page={n}&sort=FLD_PA_ANNOUNCE_DATE&direction=asc",
                                                  "expected": 20}}
                  for n in range(1, ANNOUNCEMENT_PAGES + 1)],
    },
]

# health checks the hub runs every minute; work for a project holds while its probe fails. The announcements list (114 KB) rather
# than the home page (1.6 MB), and its column header, so the probe also notices a changed layout.
PROBES = [{"name": f"{FAMILY}:ibbi.gov.in", "url": f"{SITE}/public-announcement?page=1", "expect": "Type of PA"}]
