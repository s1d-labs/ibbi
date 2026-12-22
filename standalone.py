"""Run a whole project without the hub, e.g. from a box in India when ibbi.gov.in refuses the pool's runners.

    python standalone.py <project> [workers] [out dir]      e.g. python standalone.py ibbi-debtors 3 out

Walks every queue item family.py defines for the project, with the same code the pool runs (crawl.work), `workers` items at a
time (default 2; each worker is sequential and polite, like one pool worker). Writes out/<project>/items/<key>.jsonl per item
(records) and out/<project>/raw/<key>.json.gz (pages), so a stopped run resumes where it left off; failed items are retried
up to 3 times, then listed in out/<project>/failed.json. At the end, out/<project>.jsonl has every record once. A debtor listed
twice (a CIRP row and a Liquidation row) has its tabs fetched once and both rows in `claims_list`.
"""
import gzip
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

import crawl
from family import PROJECTS


class Hub(crawl.LocalHub):
    """LocalHub with thread-safe counters; failures go to a jsonl file."""

    def __init__(self, failures_path):
        super().__init__()
        self.lock = threading.Lock()
        self.failures_path = failures_path

    def metric(self, name, value=1):
        with self.lock:
            self.counts[name] = self.counts.get(name, 0) + value

    def failure(self, kind, key, reason="", **detail):
        with self.lock, open(self.failures_path, "a") as f:
            f.write(json.dumps({"kind": kind, "key": key, "reason": reason, **detail}) + "\n")


def read_records(base):
    for f in sorted((base / "items").glob("*.jsonl")):
        for line in f.read_text().splitlines():
            yield json.loads(line)


def merge(old, new):
    """One record per id. Debtors: keep the copy with the most tabs, and every claims-list row; anything else: the later one."""
    if old is None or "claims_list" not in new["data"]:
        return new
    a, b = old["data"], new["data"]
    tabs = lambda d: sum(k in d for k in ("processes", "announcements", "orders"))
    base = dict(b if tabs(b) >= tabs(a) else a)
    rows = {json.dumps(r, sort_keys=True): r for r in a["claims_list"] + b["claims_list"]}
    base["claims_list"] = list(rows.values())
    return {"record_id": new["record_id"], "data": base}


def retry_incomplete(hub, base):
    """Debtors with a tab that didn't load or parse: fetch their tabs once more. Appended to items/_retry.jsonl; the merge keeps
    whichever copy has more tabs."""
    latest = {}
    for r in read_records(base):
        latest[r["record_id"]] = merge(latest.get(r["record_id"]), r)
    todo = [r["data"] for r in latest.values() if r["data"].get("incomplete")]
    print(f"retrying the tabs of {len(todo)} incomplete debtor(s)", flush=True)
    session = requests.Session()
    with open(base / "items" / "_retry.jsonl", "a") as f:
        for d in todo:
            rec = crawl.debtor_details(hub, session, {k: d[k] for k in ("cin", "name", "claims_list")}, {})
            f.write(json.dumps({"record_id": d["cin"], "data": rec}, ensure_ascii=False) + "\n")
            print(f"  {d['cin']}: {rec.get('incomplete') or 'complete'}", flush=True)


def main(project, workers=2, out="out"):
    p = next(p for p in PROJECTS if p["name"] == project)
    crawl.LIST, crawl.SITE = p["env"]["LIST"], p["env"]["SITE"]
    crawl.DEADLINE = float("inf")
    base = Path(out) / project
    (base / "items").mkdir(parents=True, exist_ok=True)
    (base / "raw").mkdir(exist_ok=True)
    hub, local = Hub(base / "failures.jsonl"), threading.local()
    todo = [i for i in p["items"] if not (base / "items" / f"{i['key']}.jsonl").exists()]
    fetched = {r["record_id"] for r in read_records(base) if "processes" in r["data"]}     # debtors whose tabs are in hand
    print(f"{project}: {len(p['items'])} items, {len(todo)} to do, {workers} workers", flush=True)
    failed, done, t0 = {}, [0], time.time()

    def one(item):
        if not hasattr(local, "session"):
            local.session = requests.Session()
        for attempt in range(3):
            try:
                rows, pages, error = crawl.work(hub, local.session, {**item, "known": fetched})
            except requests.RequestException as e:          # fetch() catches these; belt and braces
                rows, pages, error = [], {}, f"{type(e).__name__}"
            if pages:
                (base / "raw" / f"{item['key']}.json.gz").write_bytes(gzip.compress(json.dumps(pages).encode()))
            if not error:
                tmp = base / "items" / f"{item['key']}.jsonl.tmp"
                tmp.write_text("".join(json.dumps({"record_id": r, "data": d}, ensure_ascii=False) + "\n" for r, d in rows))
                tmp.rename(tmp.with_suffix(""))
                with hub.lock:
                    fetched.update(r for r, d in rows if "processes" in d)
                    done[0] += 1
                    failed.pop(item["key"], None)
                    print(f"{item['key']}: {len(rows)} records ({done[0]}/{len(todo)}, {(time.time() - t0) / 60:.0f} min) "
                          f"{hub.counts}", flush=True)
                return
            with hub.lock:
                failed[item["key"]] = error
            print(f"{item['key']}: attempt {attempt + 1} failed: {error}", flush=True)
            time.sleep(60 * (attempt + 1))                  # the site is struggling: back off before trying again

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, todo))
    (base / "failed.json").write_text(json.dumps(failed, indent=1))
    if crawl.LIST == "debtors":
        retry_incomplete(hub, base)
    records = {}
    for r in read_records(base):
        records[r["record_id"]] = merge(records.get(r["record_id"]), r)
    with open(Path(out) / f"{project}.jsonl", "w") as f:
        for r in records.values():
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"{project}: {len(records)} records in {out}/{project}.jsonl, {len(failed)} item(s) failed, counters {hub.counts}", flush=True)


if __name__ == "__main__":
    main(sys.argv[1], int(sys.argv[2]) if len(sys.argv) > 2 else 2, sys.argv[3] if len(sys.argv) > 3 else "out")
