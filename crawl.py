"""The family's `crawl` task (see scrape.json). Try it without the hub: python crawl.py --local <url> [max debtors]
The pool worker runs it with the assignment's env and: SCRAPE_POOL_PROJECT (which project), SCRAPE_JOB_INDEX /
SCRAPE_TOTAL_JOBS (this worker's slice), SCRAPE_MAX_HOURS (time budget), plus the project's LIST (which IBBI list it walks).

LIST=debtors: each queue item is one page of ibbi.gov.in/claims/claim-process (50 corporate debtors under CIRP or liquidation,
keyed by CIN). For every debtor it also reads three tabs of the debtor's page: inner-process (process type, insolvency
commencement dates, professionals), pub-process (public announcements) and order-process (NCLT/NCLAT/SC orders, whose remarks
say ADMITTED, LIQUIDATION, Approval of Resolution Plan, WITHDRAWN, ...). One record per debtor, id = CIN (or LLPIN).

LIST=announcements: each queue item is one page of ibbi.gov.in/public-announcement (20 announcements of CIRP, liquidation,
voluntary liquidation and pre-pack), oldest first so pages stay put as new announcements arrive. One record per announcement.

Raw pages of each item go to the family's bucket (raw/<key>.json.gz, {url: html}) so records can be re-parsed later.
Requests are sequential (a government site), at least MIN_DELAY_S apart, slower when the hub says so.
"""
import gzip
import hashlib
import html
import json
import os
import re
import sys
import time
from datetime import datetime
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

PROJECT = os.environ.get("SCRAPE_POOL_PROJECT", "")
SITE = os.environ.get("SITE", "https://ibbi.gov.in")
LIST = os.environ.get("LIST", "")
DEADLINE = time.time() + float(os.environ.get("SCRAPE_MAX_HOURS", "1")) * 3600 - 120
UA = "s1d-labs scraper (https://github.com/s1d-labs)"
MIN_DELAY_S = 1.0
DEBTOR_TABS = ("inner-process", "pub-process", "order-process")
MAX_TAB_FAILURES = 5          # more failed debtor tabs than this on one list page: give the item back, the site is struggling


# ---------------------------------------------------------------- parsing (pure: tested on saved pages in tests/pages)

def clean(el):
    """Text of a tag (or a string) with whitespace collapsed; '' for None."""
    if el is None:
        return ""
    s = el if isinstance(el, str) else el.get_text(" ")
    while html.unescape(s) != s:                       # some names come escaped twice in the source: V&amp;amp;RO -> V&RO
        s = html.unescape(s)
    return re.sub(r"\s+", " ", s).strip()


DATE_FORMATS = ("%d-%m-%Y", "%d-%b-%Y", "%d %b, %Y", "%d %B, %Y", "%d %B %Y")


def iso_date(s):
    """'26-09-2017', '18-Dec-2024', '17 May, 2018', '14th September, 2026' -> '2017-09-26'. Blank, N/E, N/A and the site's
    01-01-1970 placeholder -> None. Anything else unparseable is kept as written."""
    s = clean(s)
    if not s or s.upper() in ("N/E", "N/A", "NA", "-") or s == "01-01-1970":
        return None
    t = re.sub(r"^(\d{1,2})(st|nd|rd|th)\b", r"\1", s)
    for f in DATE_FORMATS:
        try:
            return datetime.strptime(t, f).date().isoformat()
        except ValueError:
            pass
    return s


def doc_url(a):
    """Absolute URL of a document link: a real href, or the one inside onclick="newwindow1('...')" (the site uses both)."""
    if a is None:
        return None
    m = re.search(r"newwindow1\(\s*'([^']+)'", a.get("onclick") or "")
    href = m.group(1) if m else (a.get("href") or "")
    href = href.strip()
    while html.unescape(href) != href:                 # older links come escaped once or twice more: C &amp;amp; C ...
        href = html.unescape(href)
    if not href or href.lower().startswith("javascript"):
        return None
    u = urljoin(SITE + "/", href)
    return re.sub(r"(?<!:)//+", "/", u)                  # the site writes https://ibbi.gov.in//uploads/...


UNQUOTED_PDF = re.compile(r"""href=(?!["'])([^>]*?\.pdf)(?=[\s>])""", re.I)


def soup_of(page):
    """Parsed page. Older rows write <a href=https://.../Form A- Some Name_2018-11-27 11:17:10.pdf download>, unquoted with
    spaces, which a parser cuts at the first space; quote those first."""
    return BeautifulSoup(UNQUOTED_PDF.sub(r'href="\1"', page), "html.parser")


def find_table(soup, header):
    """The first table with a header cell containing `header`."""
    for t in soup.find_all("table"):
        if any(header in clean(th) for th in t.find_all("th")):
            return t
    return None


def data_rows(table, ncols):
    """<td> lists of the table's data rows: rows with exactly `ncols` cells (skips 'Back', 'No Result Found' and the like)."""
    return [tds for tds in (tr.find_all("td", recursive=False) for tr in table.find_all("tr")) if len(tds) == ncols]


def parse_debtor_list(page):
    """Debtors on one page of /claims/claim-process, or None if the page has no such list (error page, new layout)."""
    t = find_table(soup_of(page), "Latest Claim As On Date")
    if t is None:
        return None
    out = []
    for td in data_rows(t, 5):
        a = td[0].find("a", href=True)
        if not a or "/version-details/" not in a["href"]:
            continue
        view = td[4].find("a", href=True)
        out.append({"cin": a["href"].rstrip("/").rsplit("/", 1)[1].upper(), "name": clean(a), "professional": clean(td[1]),
                    "process": clean(td[2]), "latest_claim_date": iso_date(td[3]),
                    "claims_url": urljoin(SITE + "/", view["href"]) if view else None})
    return out


def parse_inner(page):
    """'Details About CD' tab: the debtor's facts and, per process, its insolvency commencement date (ICD) and professionals."""
    if "ASSIGNMENT NOT APPROVED YET" in page:          # IBBI hasn't approved the IRP's assignment: no details yet
        return {"assignment_not_approved": True, "processes": []}
    soup = soup_of(page)
    facts = {}
    for t in soup.find_all("table"):
        cells = [clean(td) for td in t.find_all("td")]
        if cells[:1] == ["CIN No"]:
            facts = {cells[i]: cells[i + 1] for i in range(0, len(cells) - 1, 2)}
            break
    else:
        return None
    processes = []
    for box in soup.select("div.processbx"):
        m = re.search(r"ICD:\s*(.*)", clean(box))
        pros = []
        t = box.find_next("table")
        for td in (data_rows(t, 3) if t else []):
            pros.append({"name": clean(td[0]), "registration_no": clean(td[1]), "role": clean(td[2])})
        processes.append({"icd": iso_date(m.group(1)) if m else None, "professionals": pros})
    return {"cin": facts.get("CIN No", "").upper(), "name": facts.get("Name of the Corporate Debtor", ""),
            "process_initiated": facts.get("Process Initiated", ""), "applicant": facts.get("Name of the Applicant", ""),
            "sector": facts.get("Sector of business of CD", ""), "processes": processes}


def parse_debtor_announcements(page):
    """'Public Announcement' tab of a debtor: [{date, type, ...}], [] when there are none, None if the tab did not render."""
    t = find_table(soup_of(page), "Public Announcement Type")
    if t is None:
        return None
    return [{"date": iso_date(td[0]), "last_date_of_submission": iso_date(td[1]), "type": clean(td[2]),
             "applicant": clean(td[3]), "professional": clean(td[4]), "professional_address": clean(td[5]),
             "pdf": doc_url(td[6].find("a")), "remarks": clean(td[7])} for td in data_rows(t, 8)]


def parse_orders(page):
    """'Orders' tab of a debtor: [{date, court, bench, subject, remarks, pdf}], [] when none, None if the tab did not render."""
    t = find_table(soup_of(page), "Court/Tribunal")
    if t is None:
        return None
    return [{"date": iso_date(td[0]), "court": clean(td[1]), "bench": clean(td[2]),
             "subject": re.sub(r"\s*\(\d+(\.\d+)?\s*[KMG]B\)$", "", clean(td[3])), "remarks": clean(td[4]).rstrip(" |"),
             "pdf": doc_url(td[3].find("a"))} for td in data_rows(t, 5)]


def announcement_id(data):
    """Stable record id: the announcement's PDF path (unique per upload) and debtor, else its type, date, debtor and professional."""
    basis = (f"{data['pdf']}|{data['corporate_debtor']}" if data["pdf"]
             else "|".join([data["type"], str(data["date"]), data["corporate_debtor"], data["professional"]]))
    return hashlib.sha1(basis.encode()).hexdigest()[:20]


def parse_announcements(page):
    """[(record_id, data)] for one page of /public-announcement, or None if the page has no announcement list."""
    t = find_table(soup_of(page), "Type of PA")
    if t is None:
        return None
    out = []
    for td in data_rows(t, 8):
        data = {"type": clean(td[0]), "date": iso_date(td[1]), "last_date_of_submission": iso_date(td[2]),
                "corporate_debtor": clean(td[3]), "applicant": clean(td[4]), "professional": clean(td[5]),
                "pdf": doc_url(td[6].find("a", href=True)), "remarks": clean(td[7])}
        out.append((announcement_id(data), data))
    return out


# ---------------------------------------------------------------- fetching

class LocalHub:
    """Stand-in for HubClient so `--local` runs without the hub: counters and failures go to stderr, records to stdout."""
    settings = {"threads": 1, "delay_ms": 0, "paused": False}

    def __init__(self):
        self.counts = {}

    def metric(self, name, value=1):
        self.counts[name] = self.counts.get(name, 0) + value

    def error(self, n=1):
        self.metric("errors", n)

    def block(self, n=1):
        self.metric("blocked", n)

    def failure(self, kind, key, reason="", **detail):
        print(f"failure {kind} {key}: {reason} {detail}", file=sys.stderr)

    def clear_failure(self, kind, key):
        pass


class OutOfTime(Exception):
    pass


def fetch(hub, session, url):
    """(status, text): status 200 with the page, another HTTP status with None, or 0 for a connection error or timeout."""
    t = time.time()
    try:
        r = session.get(url, timeout=60, headers={"User-Agent": UA})
    except requests.RequestException:
        hub.metric("http_error")
        hub.error()
        return 0, None
    hub.metric("n_http")
    hub.metric("t_http_s", time.time() - t)
    if r.status_code != 200:
        hub.metric(f"http_{r.status_code}")
        if r.status_code in (403, 429, 503):
            hub.block()
        return r.status_code, None
    if not r.encoding or r.encoding.lower() == "iso-8859-1":     # no charset declared: requests guesses Latin-1; trust the content
        r.encoding = r.apparent_encoding or "utf-8"
    return 200, r.text


def pause(hub):
    time.sleep(max(MIN_DELAY_S, hub.settings.get("delay_ms", 0) / 1000))


def debtor_record(debtor, list_page):
    """A debtor's record from its claims-list row. A company that went from CIRP to liquidation has a row for each process (often
    on different pages); `claims_list` holds this page's row. standalone.py merges them; on the hub the last stored row wins,
    while the tabs (processes, announcements, orders) cover every process either way."""
    row = {k: debtor[k] for k in ("process", "professional", "latest_claim_date", "claims_url")}
    return {"cin": debtor["cin"], "name": debtor["name"], "claims_list": [{**row, "list_page": list_page}]}


def debtor_details(hub, session, rec, pages):
    """Adds the debtor's three tabs to its record; `incomplete` names tabs that did not load or parse."""
    missing = []
    for tab, parser, field in (("inner-process", parse_inner, None), ("pub-process", parse_debtor_announcements, "announcements"),
                               ("order-process", parse_orders, "orders")):
        if time.time() > DEADLINE:
            raise OutOfTime()
        pause(hub)
        url = f"{SITE}/claims/{tab}/{rec['cin']}"
        status, page = fetch(hub, session, url)
        parsed = parser(page) if page else None
        if parsed is None:
            missing.append(tab)
            hub.failure("debtor-tab", f"{rec['cin']}/{tab}", f"HTTP {status}" if page is None else "no table on the page", url=url)
            continue
        hub.clear_failure("debtor-tab", f"{rec['cin']}/{tab}")     # keyed by tab, so storing the record (id = CIN) won't clear it
        pages[url] = page
        if field:
            rec[field] = parsed
        else:
            rec.update({k: v for k, v in parsed.items() if not rec.get(k)})     # the list row's cin and name stay
    if missing:
        rec["incomplete"] = missing
    return rec


def work(hub, session, item):
    """Process one queue item. Returns (rows, pages, error): error is None when done, else a short reason to fail the item."""
    url, pages = item["payload"]["url"], {}
    pause(hub)                                         # every request waits, whoever calls work() (the pool loop, standalone.py)
    status, page = fetch(hub, session, url)
    if status == 404:
        hub.metric("past_last_page")                  # the list is shorter than the queue: nothing on this page
        return [], pages, None
    if page is None:
        return [], pages, f"list page did not load (HTTP {status})"
    pages[url] = page
    if LIST == "announcements":
        rows = parse_announcements(page)
        return (rows, pages, None) if rows is not None else ([], pages, "no announcement table on the page")
    debtors = parse_debtor_list(page)
    if debtors is None:
        return [], pages, "no debtor table on the page"
    rows, known = [], item.get("known", ())          # known: CINs whose tabs an earlier item fetched (standalone.py)
    for d in debtors[:item.get("max_debtors")]:
        rec = debtor_record(d, item["key"])
        if d["cin"] not in known:
            debtor_details(hub, session, rec, pages)
        rows.append((d["cin"], rec))
        if sum(len(r[1].get("incomplete", [])) for r in rows) > MAX_TAB_FAILURES:
            return rows, pages, f"more than {MAX_TAB_FAILURES} debtor tabs failed"
    return rows, pages, None


def local(url, max_debtors=3):
    global LIST
    LIST = LIST or ("announcements" if "public-announcement" in url else "debtors")
    hub = LocalHub()
    rows, pages, error = work(hub, requests.Session(), {"key": "local", "payload": {"url": url}, "max_debtors": max_debtors})
    for rid, data in rows:
        print(json.dumps({"record_id": rid, "data": data}, ensure_ascii=False))
    print(f"{len(rows)} records, {len(pages)} pages, error {error}, counters {hub.counts}", file=sys.stderr)


def main():
    from scrape_hub_client import HubClient      # imported here so --local works without it
    if LIST not in ("debtors", "announcements"):
        sys.exit(f"LIST must be 'debtors' or 'announcements', not {LIST!r} (set it in the project's env in family.py)")
    hub = HubClient(PROJECT, job_index=int(os.environ.get("SCRAPE_JOB_INDEX", "0")), total_jobs=int(os.environ.get("SCRAPE_TOTAL_JOBS", "1")))
    session = requests.Session()
    try:
        while time.time() < DEADLINE:
            if hub.settings.get("paused"):
                time.sleep(30)                          # the hub holds us (site down, or the family owner paused it)
                continue
            items = hub.claim(1, steal=True, retry_failed=True)
            if not items:
                break                                   # nothing left for this project: exit, the worker asks the hub for more
            item = items[0]
            try:
                rows, pages, error = work(hub, session, item)
            except OutOfTime:
                hub.complete([item["key"]], "failed", error="out of time")
                break
            if pages:
                hub.upload_many([(f"raw/{item['key']}.json.gz", gzip.compress(json.dumps(pages).encode()), "application/gzip")])
            for rid, data in rows:
                hub.record(rid, data if LIST == "debtors" else {**data, "page": item["key"]})
            if error:
                hub.complete([item["key"]], "failed", error=error)
            else:
                hub.complete([item["key"]], "done", fetched=len(rows))
        hub.close()
    except BaseException as e:
        hub.close("failed", f"{type(e).__name__}: {e}"[:200])
        raise


if __name__ == "__main__":
    if sys.argv[1:2] == ["--local"]:
        local(sys.argv[2] if len(sys.argv) > 2 else SITE + "/public-announcement?page=1&sort=FLD_PA_ANNOUNCE_DATE&direction=asc",
              int(sys.argv[3]) if len(sys.argv) > 3 else 3)
    else:
        main()
