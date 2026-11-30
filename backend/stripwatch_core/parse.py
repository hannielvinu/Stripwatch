"""Turn the government's monthly failed-batch lists into clean records.

Two input shapes are supported, both seen in the real data:
  * HTML tables (the regulator's tables republished verbatim by Medical Dialogues, and
    the newer CDSCO web listing format) -> parse_html_tables()
  * The older monthly PDF alerts (text extracted with pypdf in layout mode) -> parse_layout_text()

Pure standard library apart from pypdf (pure Python), so it runs inside AWS Lambda unchanged.
"""
from __future__ import annotations

import hashlib
import html as htmllib
import re
from html.parser import HTMLParser

from .normalize import classify, clean_text, norm_batch, parse_month

FIELDS = ("product", "batch", "mfg", "exp", "maker", "result", "lab", "source", "month")


def map_header(cells: list[str]) -> dict[int, str] | None:
    """Map column index -> field name from a header row. None if this is not a header."""
    out: dict[int, str] = {}
    for i, raw in enumerate(cells):
        c = re.sub(r"\s+", "", raw.lower())
        if not c:
            continue
        if "batch" in c:
            out[i] = "batch"
        elif "reportingmonth" in c or c in {"month", "monthyear"}:
            out[i] = "month"
        elif "reportingsource" in c:
            out[i] = "source"
        elif "manufacturedby" in c or c.startswith("manufacturer") or c == "mfgby":
            out[i] = "maker"
        elif "expiry" in c or c.startswith("exp"):
            out[i] = "exp"
        elif ("manufactu" in c and "date" in c) or c.startswith("manufactu") or "mfg" in c or c.startswith("manufa"):
            out[i] = "mfg"
        elif "result" in c or "reason" in c:
            out[i] = "result"
        elif "report" in c or "laboratory" in c or "lab" in c:
            out[i] = "lab"
        elif "product" in c or "drugname" in c or "nameof" in c or c.startswith("product"):
            out[i] = "product"
    if "batch" in out.values() and ("product" in out.values() or "exp" in out.values()):
        return out
    return None


class _TableGrabber(HTMLParser):
    """Collect every <table> as a list of rows of cell text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[list[list[str]]] = []
        self._depth = 0
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._depth += 1
            self.tables.append([])
        elif tag == "tr" and self._depth:
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "br" and self._cell is not None:
            self._cell.append(" ")

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(clean_text("".join(self._cell)))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self.tables and any(self._row):
                self.tables[-1].append(self._row)
            self._row = None
        elif tag == "table" and self._depth:
            self._depth -= 1

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)


def record_id(rec: dict) -> str:
    key = "|".join([rec.get("batch_key", ""), rec.get("product", "").lower()[:40], rec.get("report_month") or ""])
    return hashlib.sha1(key.encode()).hexdigest()[:16]


def finish(raw: dict, *, report_month: str | None, source_kind: str, source_url: str, section_hint: str = "") -> dict | None:
    """Validate and normalise one raw row. Returns None for rows that are not a batch."""
    batch = clean_text(raw.get("batch"))
    key = norm_batch(batch)
    product = clean_text(raw.get("product"))
    if len(key) < 2 or not product or key in {"NA", "NIL", "BATCHNO"}:
        return None
    month = parse_month(raw.get("month")) or report_month
    rec = {
        "product": product,
        "batch": batch,
        "batch_key": key,
        "mfg": parse_month(raw.get("mfg")),
        "exp": parse_month(raw.get("exp")),
        "maker": clean_text(raw.get("maker"))[:300],
        "result": clean_text(raw.get("result"))[:500],
        "lab": clean_text(raw.get("lab"))[:200],
        "lab_kind": "central" if re.search(r"\b(cdl|cdtl|rdtl|cdsco|central)\b", (raw.get("lab", "") + " " + raw.get("source", "")).lower()) else "state",
        "kind": classify(raw.get("result"), section_hint),
        "report_month": month,
        "source_kind": source_kind,
        "source_url": source_url,
    }
    rec["id"] = record_id(rec)
    return rec


def parse_html_tables(page_html: str, *, report_month: str | None, source_url: str) -> list[dict]:
    """Parse every failed-batch table in an HTML page."""
    g = _TableGrabber()
    g.feed(page_html)
    out: list[dict] = []
    header: dict[int, str] | None = None
    ncols = 0
    for table in g.tables:
        for row in table:
            h = map_header(row)
            if h:
                header, ncols = h, len(row)
                continue
            if header is None or len(row) < max(header) + 1 or abs(len(row) - ncols) > 1:
                continue
            raw = {f: row[i] for i, f in header.items() if i < len(row)}
            if not re.match(r"^\s*\d+\s*\.?\s*$", row[0] or "") and "batch" not in header.get(0, ""):
                # continuation fragments without a serial number are skipped
                if not row[0].strip():
                    continue
            rec = finish(raw, report_month=report_month, source_kind="html_table", source_url=source_url,
                         section_hint=" ".join(row))
            if rec:
                out.append(rec)
    return out


# ---------------------------------------------------------------- PDF (layout text)

_HEADER_KEYS = [("product", re.compile(r"Product|Name of", re.I)), ("batch", re.compile(r"Batch", re.I)),
                ("mfg", re.compile(r"Manufa(?!ctured By)|Mfg\.? Date", re.I)), ("exp", re.compile(r"Expiry", re.I)),
                ("maker", re.compile(r"Manufactured\s+By|Mfg\.? By", re.I)), ("result", re.compile(r"NSQ Result|Result|Reason", re.I)),
                ("lab", re.compile(r"Reported|Reporting", re.I))]
_ROW_START = re.compile(r"^\s{0,12}(\d{1,3})\s*\.?\s{2,}\S")
_DATE_TOKEN = re.compile(r"^(\d{1,2}\s*/\s*\d{2,4}|[A-Za-z]{3,5}\.?\s*[-/ ]\s*'?\d{2,4}|NA|N/A)$")


def _header_columns(line: str) -> list[tuple[int, str]] | None:
    cols = []
    for field, rx in _HEADER_KEYS:
        m = rx.search(line)
        if m:
            cols.append((m.start(), field))
    fields = {f for _, f in cols}
    if {"batch", "exp"} <= fields and len(cols) >= 5:
        return sorted(cols)
    return None


def _in_batch_column(line: str, cols: list[tuple[int, str]]) -> bool:
    start = len(line) - len(line.lstrip())
    starts = [c for c, _ in cols]
    for i, (c, f) in enumerate(cols):
        if f == "batch":
            end = starts[i + 1] if i + 1 < len(starts) else 10**6
            return c - 6 <= start < end
    return False


def _chunks(line: str) -> list[tuple[int, str]]:
    return [(m.start(), m.group(0)) for m in re.finditer(r"\S+(?: \S+)*", line)]


def parse_layout_text(text: str, *, report_month: str | None, source_url: str, section_hint: str = "") -> list[dict]:
    """Parse pypdf layout-mode text of a monthly alert PDF.

    A record starts at a line whose first chunk is a serial number. Every text chunk on that
    line and on the following continuation lines is assigned to the header column whose start
    is nearest to (and not far right of) the chunk start. Batch text that wraps onto a second
    line (e.g. 'RNFT-' + '016') is joined without a space.
    """
    out: list[dict] = []
    cols: list[tuple[int, str]] | None = None
    cur: dict[str, list[str]] | None = None
    hint = section_hint

    def flush():
        nonlocal cur
        if cur:
            raw = {k: (" ".join(v) if k not in ("batch",) else "".join(v)) for k, v in cur.items()}
            rec = finish(raw, report_month=report_month, source_kind="pdf_layout", source_url=source_url, section_hint=hint)
            if rec:
                out.append(rec)
        cur = None

    def assign(line: str, skip_serial: bool):
        chunks = _chunks(line)
        if skip_serial and chunks:
            chunks = chunks[1:]
        for start, txt in chunks:
            best = None
            for cstart, field in cols:
                if cstart <= start + 6:
                    best = field
            best = best or cols[0][1]
            # a date-looking chunk that landed in the product/batch column belongs to mfg/exp
            cur.setdefault(best, []).append(txt)

    for line in text.splitlines():
        if not line.strip():
            continue
        if re.search(r"spurious", line, re.I) and not _ROW_START.match(line):
            hint = "spurious"
        h = _header_columns(line)
        if h:
            flush()
            cols = h
            continue
        if cols is None:
            continue
        if _ROW_START.match(line):
            flush()
            cur = {}
            assign(line, skip_serial=True)
        elif cur is not None:
            if re.match(r"^\s*Page \d+", line) or (re.match(r"^\s*\d+\s*$", line) and not _in_batch_column(line, cols)):
                continue  # page number (a bare number inside the batch column is a wrapped batch code)
            assign(line, skip_serial=False)
    flush()
    return out


def parse_pdf(path_or_bytes, *, report_month: str | None, source_url: str) -> list[dict]:
    """Extract layout text with pypdf and parse it."""
    import io

    from pypdf import PdfReader  # vendored into the Lambda package

    data = path_or_bytes if isinstance(path_or_bytes, (bytes, bytearray)) else open(path_or_bytes, "rb").read()
    reader = PdfReader(io.BytesIO(data))
    text = "\n".join(p.extract_text(extraction_mode="layout") or "" for p in reader.pages)
    return parse_layout_text(text, report_month=report_month, source_url=source_url)


# ---------------------------------------------------------------- page metadata

def page_meta(page_html: str) -> dict:
    """Title and publish date of an article page (for the report month when rows lack one)."""
    t = re.search(r"<title>(.*?)</title>", page_html, re.S)
    d = re.search(r'"datePublished"\s*:\s*"(\d{4}-\d{2})', page_html) or re.search(
        r'article:published_time"\s+content="(\d{4}-\d{2})', page_html)
    return {"title": htmllib.unescape(clean_text(t.group(1))) if t else "", "published": d.group(1) if d else None}


_MONTH_WORDS = "january february march april may june july august september october november december".split()


def month_from_title(title: str, published: str | None) -> str | None:
    """'... Fail Tests in October' published 2025-11 -> '2025-10'; '... March 2026 ...' -> '2026-03'."""
    t = title.lower()
    for i, w in enumerate(_MONTH_WORDS, start=1):
        m = re.search(rf"\b{w}\b(?:[\s,\-]+(\d{{4}}))?", t)
        if m:
            if m.group(1):
                return f"{m.group(1)}-{i:02d}"
            if published:
                py, pm = map(int, published.split("-"))
                year = py if i <= pm else py - 1
                return f"{year}-{i:02d}"
    return None
