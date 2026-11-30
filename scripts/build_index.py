"""Build the failed-batch index and every headline number from the raw source pages.

Usage:
  python scripts/fetch_sources.py            # downloads sources into data/raw/ (re-runnable)
  python scripts/build_index.py              # parses data/raw/ -> data/index.json, data/stats.json

Every number quoted in the README comes from data/stats.json written by this script.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from stripwatch_core.normalize import months_between  # noqa: E402
from stripwatch_core.parse import month_from_title, page_meta, parse_html_tables, parse_pdf  # noqa: E402


def prev_month(ym: str) -> str:
    y, m = map(int, ym.split("-"))
    return f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"


def load_sources(raw_dir: str) -> list[dict]:
    manifest = json.load(open(os.path.join(raw_dir, "manifest.json")))
    return manifest["sources"]


def build(raw_dir: str, today: str) -> tuple[list[dict], dict]:
    sources = load_sources(raw_dir)
    per_source = []
    records: dict[str, dict] = {}
    pdf_checks = []
    for s in sources:
        path = os.path.join(raw_dir, s["file"])
        if s["type"] == "html":
            page = open(path, encoding="utf-8", errors="ignore").read()
            meta = page_meta(page)
            rm = month_from_title(meta["title"], meta["published"])
            approx = False
            if not rm and meta["published"]:
                rm, approx = prev_month(meta["published"]), True  # lists are published the month after testing
            recs = parse_html_tables(page, report_month=rm, source_url=s["url"])
            stated = re.search(r"\b(\d{2,3})\s+(?:[A-Za-z,'-]+\s+){0,4}?(?:formulations|batches|samples|drug samples|medicine samples|drugs|drug batches)\b", meta["title"], re.I)
            per_source.append({"url": s["url"], "title": meta["title"], "published": meta["published"],
                               "report_month": rm, "report_month_approx": approx, "rows": len(recs),
                               "stated": int(stated.group(1)) if stated else None})
            for r in recs:
                r["published"] = meta["published"]
                key = r["batch_key"] + "|" + (r["report_month"] or "") + "|" + r["product"].lower().split(" ")[0]
                if key not in records:
                    records[key] = r
        elif s["type"] == "pdf":
            recs = parse_pdf(path, report_month=s.get("report_month"), source_url=s["url"])
            pdf_checks.append({"url": s["url"], "report_month": s.get("report_month"), "rows": len(recs),
                               "batches": sorted({r["batch_key"] for r in recs}), "records": recs})
    recs = list(records.values())
    # Lists that exist only as PDFs: add rows the PDF parser is confident about (see is_clean_pdf_row).
    html_keys = {r["batch_key"] for r in recs}
    review = 0
    for c in pdf_checks:
        overlap = sum(1 for b in c["batches"] if b in html_keys)
        if overlap >= 0.5 * max(1, len(c["batches"])):
            continue  # this list is already covered by an HTML table
        for r in c["records"]:
            if not is_clean_pdf_row(r):
                review += 1
                continue
            r["published"] = None
            key = r["batch_key"] + "|" + (r["report_month"] or "") + "|" + r["product"].lower().split(" ")[0]
            records.setdefault(key, r)
    recs = list(records.values())
    for c in pdf_checks:
        c.pop("records", None)
    stats = compute_stats(recs, per_source, pdf_checks, today)
    stats["pdf_rows_held_for_review"] = review
    return recs, stats


def is_clean_pdf_row(r: dict) -> bool:
    """A PDF row is trusted only if its batch looks like a whole batch code and the dates parsed.

    Wrapped batch codes ('RNFT-' with '016' on the next line) and batch text that leaked into the
    product column are held back instead of guessed: a wrong batch key could raise a false alarm.
    """
    b, raw = r["batch_key"], r["batch"].strip()
    if len(b) < 4 or not re.search(r"\d", b) or raw.endswith(("-", "/")) or raw.startswith(("-", "/")):
        return False
    if not (r.get("exp") and r.get("mfg")):
        return False
    return True


def compute_stats(recs: list[dict], per_source: list[dict], pdf_checks: list[dict], today: str) -> dict:
    tables = [p for p in per_source if p["rows"] > 0]
    with_count = [p for p in tables if p["stated"] and p["stated"] >= 10]
    recall = [min(p["rows"], p["stated"]) / p["stated"] for p in with_count]
    left_at_pub, lag_from_mfg, in_date_pub, in_date_today = [], [], 0, 0
    usable = 0
    for r in recs:
        if not (r.get("exp") and r.get("report_month")):
            continue
        usable += 1
        pub = r.get("published") or r["report_month"]
        left = months_between(pub, r["exp"])
        left_at_pub.append(left)
        if left > 0:
            in_date_pub += 1
        if months_between(today, r["exp"]) >= 0:
            in_date_today += 1
        if r.get("mfg"):
            lag_from_mfg.append(months_between(r["mfg"], r["report_month"]))
    # PDF vs HTML agreement for months where both exist (two independent parses of one list)
    html_keys = {r["batch_key"] for r in recs if r["source_kind"] == "html_table"}
    agree = []
    for c in pdf_checks:
        found = sum(1 for b in c["batches"] if b in html_keys)
        covered = found >= 0.5 * max(1, len(c["batches"]))
        agree.append({"url": c["url"], "report_month": c["report_month"], "pdf_batches": len(c["batches"]),
                      "found_in_html_tables": found, "list_also_in_html": covered,
                      "share": round(found / max(1, len(c["batches"])), 3)})
    months = sorted({r["report_month"] for r in recs if r.get("report_month")})
    kinds = Counter(r["kind"] for r in recs)
    q = statistics.quantiles(left_at_pub, n=4) if len(left_at_pub) >= 4 else [None] * 3
    lq = statistics.quantiles(lag_from_mfg, n=4) if len(lag_from_mfg) >= 4 else [None] * 3
    return {
        "today": today,
        "records": len(recs),
        "unique_batches": len({r["batch_key"] for r in recs}),
        "sources_with_tables": len(tables),
        "report_months": {"first": months[0] if months else None, "last": months[-1] if months else None, "count": len(months)},
        "kinds": dict(kinds),
        "lab_kind": dict(Counter(r["lab_kind"] for r in recs)),
        "parse_recall_vs_stated": {"articles": len(with_count), "mean": round(statistics.mean(recall), 4) if recall else None,
                                   "min": round(min(recall), 4) if recall else None,
                                   "exact_or_better": sum(1 for p in with_count if p["rows"] >= p["stated"])},
        "with_expiry_and_month": usable,
        "still_in_date_when_published": {"n": in_date_pub, "share": round(in_date_pub / usable, 4) if usable else None},
        "months_left_when_published": {"median": statistics.median(left_at_pub) if left_at_pub else None,
                                       "q1": q[0], "q3": q[2]},
        "months_from_manufacture_to_flag": {"median": statistics.median(lag_from_mfg) if lag_from_mfg else None,
                                            "q1": lq[0], "q3": lq[2], "n": len(lag_from_mfg)},
        "still_in_date_today": in_date_today,
        "pdf_cross_check": agree,
        "per_source": per_source,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default=os.path.join(ROOT, "data", "raw"))
    ap.add_argument("--out", default=os.path.join(ROOT, "data"))
    ap.add_argument("--today", default=date.today().strftime("%Y-%m"))
    a = ap.parse_args()
    recs, stats = build(a.raw, a.today)
    recs.sort(key=lambda r: (r.get("report_month") or "", r["batch_key"]))
    with open(os.path.join(a.out, "index.json"), "w") as f:
        json.dump(recs, f, ensure_ascii=False, separators=(",", ":"))
    sources = [x["url"] for x in json.load(open(os.path.join(a.raw, "manifest.json")))["sources"]]
    with open(os.path.join(a.out, "index.meta.json"), "w") as f:
        json.dump({"sources": sorted(sources), "records": len(recs), "built": a.today, "last_run": None}, f, indent=1)
    with open(os.path.join(a.out, "stats.json"), "w") as f:
        json.dump(stats, f, ensure_ascii=False, indent=1)
    insight = {"records": stats["records"], "months": stats["report_months"]["count"],
               "share_pct": round(100 * stats["still_in_date_when_published"]["share"], 1),
               "median_left": stats["months_left_when_published"]["median"],
               "median_lag": int(stats["months_from_manufacture_to_flag"]["median"])}
    with open(os.path.join(ROOT, "frontend", "insight.json"), "w") as f:
        json.dump(insight, f)
    s = {k: v for k, v in stats.items() if k not in ("per_source", "pdf_cross_check")}
    print(json.dumps(s, indent=1))
    print("pdf_cross_check", json.dumps(stats["pdf_cross_check"], indent=1))


if __name__ == "__main__":
    main()
