"""Download the public source pages for the index into data/raw/ and write data/raw/manifest.json.

Sources (all public, no login):
  * CDSCO monthly NSQ / spurious alert tables as republished in full by Medical Dialogues
    (medicaldialogues.in), discovered by following links between its alert articles.
  * Copies of the CDSCO monthly alert PDFs hosted by Medical Dialogues (used to cross-check the parser).
The regulator's own site (cdsco.gov.in) is tried first by the AWS ingest job in ap-south-1; from
outside India it resets the connection, which is why the mirror is used to build the seed index.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAW = os.path.join(ROOT, "data", "raw")
BASE = "https://medicaldialogues.in"
SEEDS = ["/topics/state-drug-alert", "/topics/drug-alert", "/topics/cdsco"]
KEY = re.compile(r"(nsq|not-of-standard-quality|drug-alert|fail-cdsco|fail-quality|quality-tests|substandard|spurious|quality-failures|declared-not)", re.I)
PDFS = [  # (file on the mirror, report month it covers)
    ("/pdf_upload/nsq-alert-for-the-month-of-january-2025-277058.pdf", "2025-01"),
    ("/pdf_upload/state-nsq-alert-for-the-month-of-january-2025-276688.pdf", "2025-01"),
    ("/pdf_upload/nsq-alert-for-the-month-of-feb-2025-280934.pdf", "2025-02"),
    ("/pdf_upload/state-nsq-t-for-the-month-of-february-2025-1-281538.pdf", "2025-02"),
    ("/pdf_upload/stat2025-284675.pdf", "2025-03"),
    ("/pdf_upload/cdsco-nsq-alert-for-the-month-of-april-2025-1-287801.pdf", "2025-04"),
]
UA = {"User-Agent": "Mozilla/5.0 (compatible; StripwatchIndexer/1.0; public-health research)"}


def get(url: str) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read()


def fname(path: str, ext: str) -> str:
    return hashlib.md5(path.encode()).hexdigest() + ext


def links(page: str) -> set[str]:
    out = set()
    for h in re.findall(r'href="((?:https://medicaldialogues\.in)?/news/industry/pharma/[^"#?]+)"', page):
        h = h.replace(BASE, "")
        if KEY.search(h):
            out.add(h)
    return out


def main(max_pages: int = 400) -> None:
    os.makedirs(RAW, exist_ok=True)
    sources, queue, seen = [], [], set()
    for s in SEEDS:
        try:
            queue += sorted(links(get(BASE + s).decode("utf-8", "ignore")))
        except Exception as e:  # noqa: BLE001
            print("seed failed", s, e, file=sys.stderr)
    known = os.path.join(ROOT, "data", "source_articles.txt")  # article paths found by earlier crawls
    if os.path.exists(known):
        queue += [l.strip() for l in open(known) if l.strip()]
    while queue and len(seen) < max_pages:
        p = queue.pop(0)
        if p in seen:
            continue
        seen.add(p)
        fn = fname(p, ".html")
        fp = os.path.join(RAW, fn)
        if not os.path.exists(fp):
            try:
                data = get(BASE + p)
                open(fp, "wb").write(data)
                time.sleep(0.5)
            except Exception as e:  # noqa: BLE001
                print("fetch failed", p, e, file=sys.stderr)
                continue
        page = open(fp, encoding="utf-8", errors="ignore").read()
        sources.append({"type": "html", "url": BASE + p, "file": fn, "sha256": hashlib.sha256(page.encode()).hexdigest()})
        queue += [l for l in links(page) if l not in seen]
    for p, month in PDFS:
        fn = fname(p, ".pdf")
        fp = os.path.join(RAW, fn)
        if not os.path.exists(fp):
            open(fp, "wb").write(get(BASE + p))
        sources.append({"type": "pdf", "url": BASE + p, "file": fn, "report_month": month,
                        "sha256": hashlib.sha256(open(fp, "rb").read()).hexdigest()})
    json.dump({"fetched": time.strftime("%Y-%m-%d"), "sources": sources}, open(os.path.join(RAW, "manifest.json"), "w"), indent=1)
    print(f"{len(sources)} sources in {RAW}")


if __name__ == "__main__":
    main()
