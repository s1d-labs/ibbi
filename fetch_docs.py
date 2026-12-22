"""Download what the crawl links to, without the hub: announcement files (Form A etc.), order PDFs, and each process's claims
summary page.

    python fetch_docs.py [out dir] [workers]      e.g. python fetch_docs.py docs 3

Reads out/ibbi-debtors.jsonl and out/ibbi-announcements.jsonl (standalone.py's output) and fetches in priority order:
  0  claims summary pages; announcements of companies we know only by name (their Form A gives the CIN), except voluntary ones
  1  voluntary-liquidation announcements of name-only companies; orders that end or change a case (resolution plan approved,
     dissolution, withdrawn, dismissed)
  2  everything else (announcements of companies with a CIN, admission and liquidation orders, procedural orders)
Files land at <out>/<path on the site> (claims pages as .html.gz). <out>/manifest.jsonl gets one line per URL (status, bytes,
sha256, content type) and is what a restarted run resumes from, so files may be moved off the disk while it runs. Same
politeness as the crawl: each worker waits MIN_DELAY_S between requests and backs off when the site refuses; it also pauses
while the disk has less than MIN_FREE_GB free.
"""
import gzip
import hashlib
import json
import re
import shutil
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import unquote, urlsplit

import requests

import crawl

MIN_FREE_GB = 3
ORDER_STATUS = re.compile(r"approv.{0,25}resolution plan|resolution plan.{0,25}approv|^resolution( plan)?$|dissol|withdraw|12a|dismiss|clos")


def norm(name):
    """Company name for matching: case, punctuation and Pvt/Ltd/Co spellings ignored."""
    s = name.lower().replace("&", " and ")
    s = re.sub(r"\b(m/s\.?|messrs)\b", " ", s)
    s = re.sub(r"\bpvt\b\.?", "private", s)
    s = re.sub(r"\bltd\b\.?", "limited", s)
    s = re.sub(r"\bco\b\.?", "company", s)
    return re.sub(r"[^a-z0-9]+", "", s)


def jobs(debtors, announcements):
    """[(priority, kind, url)] without duplicates, most useful first."""
    out = {}

    def add(prio, kind, url):
        if not url or (kind != "claims" and "." not in urlsplit(url).path.rsplit("/", 1)[-1]):
            return                                          # the site's empty links: https://ibbi.gov.in/, .../uploads/announcement/
        if url not in out or prio < out[url][0]:
            out[url] = (prio, kind, url)

    names = {norm(d["name"]) for d in debtors}
    for a in announcements:
        if norm(a["corporate_debtor"]) in names:
            add(2, "announcement", a["pdf"])
        else:
            add(1 if "Voluntary" in a["type"] else 0, "announcement", a["pdf"])
    for d in debtors:
        for c in d["claims_list"]:
            add(0, "claims", c["claims_url"])
        for a in d.get("announcements", []):
            add(2, "announcement", a["pdf"])
        for o in d.get("orders", []):
            add(1 if ORDER_STATUS.search(o["remarks"].strip().lower()) else 2, "order", o["pdf"])
    return sorted(out.values())


def local_path(kind, url):
    """Where a URL is saved, relative to the out dir: its path on the site."""
    parts = [p for p in unquote(urlsplit(url).path).split("/") if p not in ("", ".", "..")]
    path = "/".join(parts) or "index"
    return path + ".html.gz" if kind == "claims" else path


def main(out="docs", workers=3):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    manifest = out / "manifest.jsonl"
    finished = set()
    if manifest.exists():
        for line in manifest.read_text().splitlines():
            m = json.loads(line)
            if m["status"] in (200, 404):
                finished.add(m["url"])
    read = lambda f: [json.loads(line)["data"] for line in open(f)]
    todo = [j for j in jobs(read("out/ibbi-debtors.jsonl"), read("out/ibbi-announcements.jsonl")) if j[2] not in finished]
    print(f"{len(finished)} done before, {len(todo)} to fetch ({sum(j[0] == 0 for j in todo)} priority 0, "
          f"{sum(j[0] == 1 for j in todo)} priority 1), {workers} workers", flush=True)
    hub, lock, local, t0 = crawl.LocalHub(), threading.Lock(), threading.local(), time.time()
    done = {"files": 0, "bytes": 0, "errors": 0}

    def one(job):
        prio, kind, url = job
        if not hasattr(local, "session"):
            local.session = requests.Session()
        while shutil.disk_usage(out).free < MIN_FREE_GB * 1e9:
            time.sleep(60)                                  # wait for the files to be moved off this disk
        for attempt in range(3):
            crawl.pause(hub)
            rec = {"url": url, "kind": kind, "priority": prio}
            try:
                r = local.session.get(url, headers={"User-Agent": crawl.UA}, timeout=180)
                rec.update(status=r.status_code, content_type=r.headers.get("Content-Type", ""))
                body = r.content
            except requests.RequestException as e:
                rec.update(status=0, error=type(e).__name__)
                body = b""
            if rec["status"] == 200:
                path = local_path(kind, url)
                data = gzip.compress(body) if kind == "claims" else body
                dest = out / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                tmp = dest.with_name(dest.name + ".part")
                tmp.write_bytes(data)
                tmp.rename(dest)
                rec.update(path=path, bytes=len(body), sha256=hashlib.sha256(body).hexdigest(),
                           html_instead=kind != "claims" and body[:200].lstrip().lower().startswith((b"<!doctype", b"<html")))
            with lock:
                with open(manifest, "a") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                if rec["status"] == 200:
                    done["files"] += 1
                    done["bytes"] += rec["bytes"]
                elif rec["status"] != 404:
                    done["errors"] += 1
                if done["files"] % 500 == 0 or rec["status"] not in (200, 404):
                    print(f"{done['files']} files, {done['bytes'] / 1e9:.2f} GB, {done['errors']} errors, "
                          f"{(time.time() - t0) / 60:.0f} min; last: {rec['status']} p{prio} {kind} {url[-60:]}", flush=True)
            if rec["status"] in (200, 404):
                return
            time.sleep(60 * (attempt + 1) if rec["status"] in (0, 403, 429, 500, 502, 503, 504) else 5)

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, todo))
    print(f"finished: {done['files']} files, {done['bytes'] / 1e9:.2f} GB, {done['errors']} errors, "
          f"{(time.time() - t0) / 60:.0f} min", flush=True)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "docs", int(sys.argv[2]) if len(sys.argv) > 2 else 3)
