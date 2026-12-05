"""Daily job: find new failed-batch lists, add them to the index, warn every family that owns a flagged batch.

Order of sources (first that answers wins, all are tried each run):
  1. the regulator's own pages (cdsco.gov.in) - any table with batch/expiry columns, and linked PDFs;
  2. the Medical Dialogues republication of each monthly list (full tables), used when (1) is unreachable.
Only records not already in the index are 'new'. A family is alerted once per (shelf, record).
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import urllib.request

from .match import Index, evidence, verdict
from .normalize import confusable_key
from .parse import month_from_title, page_meta, parse_html_tables, parse_pdf

UA = {"User-Agent": "Mozilla/5.0 (compatible; Stripwatch/1.0; public-health alerts)"}
OFFICIAL = ["https://cdsco.gov.in/opencms/opencms/en/Notifications/Alerts/",
            "https://cdsco.gov.in/opencms/opencms/en/Latest-Alerts/"]
MIRROR_BASE = "https://medicaldialogues.in"
MIRROR_TOPICS = ["/topics/state-drug-alert", "/topics/drug-alert"]
KEY = re.compile(r"(nsq|not-of-standard-quality|drug-alert|fail-cdsco|fail-quality|quality-tests|substandard|spurious|quality-failures)", re.I)


def fetch(url: str, timeout: int = 25) -> bytes:
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return r.read()


def prev_month(ym: str) -> str:
    y, m = map(int, ym.split("-"))
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def discover(seen_sources: set[str], log: list) -> list[tuple[str, str, bytes]]:
    """Return (kind, url, body) for source documents not processed before."""
    found: list[tuple[str, str, bytes]] = []
    for page in OFFICIAL:
        try:
            body = fetch(page).decode("utf-8", "ignore")
            log.append({"source": page, "ok": True})
            for href in re.findall(r'href="([^"]+\.pdf)"', body, re.I):
                url = href if href.startswith("http") else "https://cdsco.gov.in" + href
                if re.search(r"nsq|spurious|alert", url, re.I) and url not in seen_sources:
                    try:
                        found.append(("pdf", url, fetch(url, 40)))
                    except Exception as e:  # noqa: BLE001
                        log.append({"source": url, "ok": False, "error": str(e)[:120]})
            if parse_html_tables(body, report_month=None, source_url=page) and page + "#tables" not in seen_sources:
                found.append(("html", page + "#tables", body.encode()))
        except Exception as e:  # noqa: BLE001
            log.append({"source": page, "ok": False, "error": str(e)[:120]})
    for t in MIRROR_TOPICS:
        try:
            body = fetch(MIRROR_BASE + t).decode("utf-8", "ignore")
            log.append({"source": MIRROR_BASE + t, "ok": True})
        except Exception as e:  # noqa: BLE001
            log.append({"source": MIRROR_BASE + t, "ok": False, "error": str(e)[:120]})
            continue
        paths = {h.replace(MIRROR_BASE, "") for h in re.findall(r'href="((?:https://medicaldialogues\.in)?/news/industry/pharma/[^"#?]+)"', body)}
        for p in sorted(paths):
            url = MIRROR_BASE + p
            if KEY.search(p) and url not in seen_sources:
                try:
                    found.append(("html", url, fetch(url)))
                    time.sleep(0.3)
                except Exception as e:  # noqa: BLE001
                    log.append({"source": url, "ok": False, "error": str(e)[:120]})
    return found


def parse_source(kind: str, url: str, body: bytes) -> list[dict]:
    if kind == "pdf":
        return parse_pdf(body, report_month=None, source_url=url)
    page = body.decode("utf-8", "ignore")
    meta = page_meta(page)
    rm = month_from_title(meta["title"], meta["published"]) or (prev_month(meta["published"]) if meta["published"] else None)
    recs = parse_html_tables(page, report_month=rm, source_url=url.replace("#tables", ""))
    for r in recs:
        r["published"] = meta["published"]
    return recs


def merge(existing: list[dict], incoming: list[dict]) -> tuple[list[dict], list[dict]]:
    """Add incoming records whose (batch, month, product word) is new. Returns (all, new)."""
    def k(r):
        return r["batch_key"] + "|" + (r.get("report_month") or "") + "|" + r["product"].lower().split(" ")[0]
    have = {k(r) for r in existing}
    new = []
    for r in incoming:
        if k(r) not in have:
            have.add(k(r))
            new.append(r)
    return existing + new, new


def alerts_for(new_records: list[dict], store) -> list[dict]:
    """Every (shelf, item, record) where a newly listed record matches a watched medicine."""
    out = []
    for rec in new_records:
        rows = store.watchers(rec["batch_key"])
        for row in rows:
            item = store.get(f"S#{row['shelf']}", f"I#{row['item']}")
            if not item:
                continue
            v = verdict(evidence(item, rec))
            if v in ("match", "possible") and not store.get(f"S#{row['shelf']}", f"A#{rec['id']}"):
                out.append({"shelf": row["shelf"], "item": item, "record": rec, "verdict": v})
    return out


def run(store, notify_fn, now: float | None = None) -> dict:
    """One ingest pass. notify_fn(alert, shelf_meta) sends the message and returns a channel string."""
    now = now or time.time()
    log: list = []
    records, meta = store.load_index_records()
    seen = set(meta.get("sources", []))
    docs = discover(seen, log)
    incoming = []
    for kind, url, body in docs:
        try:
            recs = parse_source(kind, url, body)
            incoming += recs
            log.append({"source": url, "rows": len(recs)})
        except Exception as e:  # noqa: BLE001
            log.append({"source": url, "ok": False, "error": "parse: " + str(e)[:120]})
        seen.add(url)
    merged, new = merge(records, incoming)
    sent = 0
    for a in alerts_for(new, store):
        shelf = store.get(f"S#{a['shelf']}", "META") or {}
        channel = notify_fn(a, shelf)
        store.put(f"S#{a['shelf']}", f"A#{a['record']['id']}", {"record": json.dumps(a["record"], ensure_ascii=False)[:4000],
                                                                 "verdict": a["verdict"], "item": a["item"].get("batch", ""),
                                                                 "sent": int(now), "channel": channel or "app"})
        sent += 1
    meta.update(sources=sorted(seen), last_run=int(now), last_new=len(new), records=len(merged),
                official_reachable=any(l.get("ok") for l in log if "cdsco.gov.in" in l.get("source", "")))
    store.save_index_records(merged, meta)  # also records which sources were seen, even with no new rows
    run_id = hashlib.sha1(str(now).encode()).hexdigest()[:8]
    store.put("RUN", f"{int(now)}#{run_id}", {"new": len(new), "alerts": sent, "log": json.dumps(log)[:30000]})
    return {"new_records": len(new), "alerts": sent, "sources_checked": len(log), "log": log}


def replay_month(store, month: str, deliver_fn, shelf_id: str | None = None, now: float | None = None) -> list[dict]:
    """Run the alert step for one already-published monthly list, as if it had just arrived.

    Used to demonstrate the alert loop on a real list (e.g. at a live demo) without inventing data.
    Families already alerted for a record are not alerted again.
    """
    now = now or time.time()
    _, _ = store.index()
    recs = [r for r in store._cache.get("records", []) if r.get("report_month") == month]
    sent = []
    for a in alerts_for(recs, store):
        if shelf_id and a["shelf"] != shelf_id:
            continue
        shelf = store.get(f"S#{a['shelf']}", "META") or {}
        channel = deliver_fn(a, shelf)
        store.put(f"S#{a['shelf']}", f"A#{a['record']['id']}", {"record": json.dumps(a["record"], ensure_ascii=False)[:4000],
                                                                 "verdict": a["verdict"], "item": a["item"].get("batch", ""),
                                                                 "sent": int(now), "channel": channel or "app", "replay": month})
        sent.append({"shelf": a["shelf"], "batch": a["record"]["batch"], "verdict": a["verdict"], "channel": channel})
    return sent


def check_shelf_now(store, shelf_id: str) -> list[dict]:
    """Verdicts for every item on a shelf against the current index (used when a family opens their link)."""
    idx, _ = store.index()
    out = []
    for it in store.items(shelf_id):
        out.append({**it, "check": idx.check(it)})
    return out


__all__ = ["run", "merge", "alerts_for", "check_shelf_now", "parse_source", "confusable_key", "Index"]
