"""Decide whether a medicine in the user's box is on a failed-batch list.

The AI only *reads* the strip. This module, plain deterministic code, decides the match, so the
same input always gives the same answer and every answer can be explained.

Verdicts
  'match'    batch codes equal after normalisation AND the product agrees (or the batch code is
             long and distinctive enough to stand alone) AND the expiry does not contradict.
  'possible' the codes only meet after look-alike correction (O/0, S/5, ...), or the product or
             expiry evidence is weak or contradicts. Shown as "check with your chemist", never as safe/unsafe.
  'none'     nothing on the lists for this batch (which is NOT a statement that it is safe).
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .normalize import confusable_key, name_tokens, norm_batch, parse_month

DISTINCTIVE_LEN = 7  # batch keys at least this long, with letters and digits, are rarely shared


@dataclass
class Evidence:
    batch_exact: bool
    batch_confusable: bool
    product_overlap: float  # 0..1
    expiry: str  # 'same' | 'different' | 'unknown'
    distinctive: bool


def product_overlap(user_name: str, listed_name: str) -> float:
    """Share of the user's product-name tokens that appear in the listed product name.

    Uses containment, not Jaccard, because lists carry long generic names
    ('Pantoprazole Sodium I.P 40mg (Brand Name : PAN-40)') while a strip says 'PAN 40'.
    """
    u, l = name_tokens(user_name), name_tokens(listed_name)
    if not u or not l:
        return 0.0
    hits = sum(1 for t in u if t in l or any(x.startswith(t) or t.startswith(x) for x in l if len(x) > 3 and len(t) > 3))
    return hits / len(u)


def is_distinctive(batch_key: str) -> bool:
    return len(batch_key) >= DISTINCTIVE_LEN and bool(re.search(r"[A-Z]", batch_key)) and bool(re.search(r"\d", batch_key))


def evidence(user: dict, rec: dict) -> Evidence:
    ub = norm_batch(user.get("batch"))
    exact = ub == rec["batch_key"]
    conf = (not exact) and confusable_key(ub) == confusable_key(rec["batch_key"])
    ue = parse_month(user.get("exp")) if user.get("exp") else None
    if ue and rec.get("exp"):
        exp = "same" if ue == rec["exp"] else "different"
    else:
        exp = "unknown"
    return Evidence(exact, conf, product_overlap(user.get("product", ""), rec.get("product", "")), exp,
                    is_distinctive(rec["batch_key"]))


def verdict(ev: Evidence) -> str:
    if not (ev.batch_exact or ev.batch_confusable):
        return "none"
    if ev.batch_confusable:
        return "possible"
    if ev.expiry == "different":
        return "possible"
    if ev.product_overlap >= 0.5:
        return "match"
    if ev.distinctive and ev.product_overlap > 0:
        return "match"
    if ev.distinctive and ev.expiry == "same":
        return "match"
    return "possible"


class Index:
    """In-memory lookup: normalised batch key and look-alike key -> records."""

    def __init__(self, records: list[dict]):
        self.by_key: dict[str, list[dict]] = {}
        self.by_conf: dict[str, list[dict]] = {}
        for r in records:
            self.by_key.setdefault(r["batch_key"], []).append(r)
            self.by_conf.setdefault(confusable_key(r["batch_key"]), []).append(r)

    def candidates(self, batch: str) -> list[dict]:
        k = norm_batch(batch)
        if len(k) < 2:
            return []
        seen, out = set(), []
        for r in self.by_key.get(k, []) + self.by_conf.get(confusable_key(k), []):
            if r["id"] not in seen:
                seen.add(r["id"])
                out.append(r)
        return out

    def check(self, user: dict) -> dict:
        """Best verdict for one medicine the user has, with the evidence behind it."""
        best, best_rank = None, -1
        rank = {"none": 0, "possible": 1, "match": 2}
        for rec in self.candidates(user.get("batch", "")):
            ev = evidence(user, rec)
            v = verdict(ev)
            score = rank[v] * 10 + ev.product_overlap
            if score > best_rank:
                best, best_rank = (v, ev, rec), score
        if not best or best[0] == "none":
            return {"verdict": "none", "batch_key": norm_batch(user.get("batch"))}
        v, ev, rec = best
        return {"verdict": v, "batch_key": norm_batch(user.get("batch")), "record": public_record(rec),
                "evidence": {"batch": "exact" if ev.batch_exact else "look-alike", "product_overlap": round(ev.product_overlap, 2),
                             "expiry": ev.expiry}}


def public_record(r: dict) -> dict:
    keys = ("id", "product", "batch", "mfg", "exp", "maker", "result", "lab", "kind", "report_month", "source_url")
    return {k: r.get(k) for k in keys}
