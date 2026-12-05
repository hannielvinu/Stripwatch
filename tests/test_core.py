"""Unit tests for normalisation, matching, parsing, storage and the alert loop.

Run: python -m pytest -q
"""
import base64
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "backend"))

from stripwatch_core import ingest  # noqa: E402
from stripwatch_core.match import Index, evidence, product_overlap, verdict  # noqa: E402
from stripwatch_core.normalize import confusable_key, months_between, norm_batch, parse_month  # noqa: E402
from stripwatch_core.parse import month_from_title, parse_html_tables, parse_layout_text  # noqa: E402
from stripwatch_core.reader import parse_json_reply  # noqa: E402
from stripwatch_core.store import FileStore  # noqa: E402

INDEX = json.load(open(os.path.join(ROOT, "data", "index.json")))


def rec(batch, product, exp="2027-04", kind="nsq", month="2025-10"):
    r = {"batch": batch, "batch_key": norm_batch(batch), "product": product, "exp": exp, "kind": kind,
         "report_month": month, "id": norm_batch(batch) + product[:3]}
    return r


# ---------------------------------------------------------------- normalisation
@pytest.mark.parametrize("raw,key", [("B.No.: mt-24e30", "MT24E30"), ("SR-13", "SR13"), ("Batch No. AGT4055 4", "AGT40554"),
                                     ("Lot 24/017", "24017"), ("  t24 / 009 ", "T24009")])
def test_norm_batch(raw, key):
    assert norm_batch(raw) == key


@pytest.mark.parametrize("raw,ym", [("11/2023", "2023-11"), ("09/23", "2023-09"), ("Mar-24", "2024-03"), ("Feb-2025", "2025-02"),
                                    ("MAR-2026", "2026-03"), ("Sept. 2025", "2025-09"), ("NA", None), ("", None), ("13/2025", None)])
def test_parse_month(raw, ym):
    assert parse_month(raw) == ym


def test_months_between():
    assert months_between("2025-10", "2027-04") == 18
    assert months_between("2026-11", "2026-10") == -1


def test_confusable_key_merges_lookalikes():
    assert confusable_key("SR13") == confusable_key("5R13")
    assert confusable_key("MO24H27") == confusable_key("M024H27")


# ---------------------------------------------------------------- matching
def test_exact_batch_and_product_is_match():
    ev = evidence({"product": "Coldrif Syrup", "batch": "SR-13"}, rec("SR-13", "Coldrif Syrup (Paracetamol, Phenylephrine)"))
    assert verdict(ev) == "match"


def test_short_batch_without_product_is_only_possible():
    # '1030' is a real listed batch (Thyroxine). A different medicine with batch 1030 must not be told it failed.
    ev = evidence({"product": "", "batch": "1030"}, rec("1030", "Thyroxine Sodium Tablets IP 50mcg"))
    assert verdict(ev) == "possible"


def test_short_batch_other_product_is_possible_not_match():
    ev = evidence({"product": "Dolo 650", "batch": "1030"}, rec("1030", "Thyroxine Sodium Tablets IP 50mcg"))
    assert verdict(ev) == "possible"


def test_lookalike_read_is_possible():
    ev = evidence({"product": "Coldrif", "batch": "5R-13"}, rec("SR-13", "Coldrif Syrup"))
    assert ev.batch_confusable and verdict(ev) == "possible"


def test_expiry_contradiction_downgrades():
    ev = evidence({"product": "PAN 40", "batch": "25444650", "exp": "01/2027"}, rec("25444650", "Pantoprazole Sodium (Brand Name : PAN-40)", exp="2028-05"))
    assert verdict(ev) == "possible"


def test_distinctive_batch_with_same_expiry_matches_without_name():
    ev = evidence({"product": "", "batch": "BCT25-0153", "exp": "03/2027"}, rec("BCT25-0153", "Pantoprazole (Astepan-40)", exp="2027-03"))
    assert verdict(ev) == "match"


def test_different_batch_is_none():
    ev = evidence({"product": "Coldrif", "batch": "SR-14"}, rec("SR-13", "Coldrif Syrup"))
    assert verdict(ev) == "none"


def test_product_overlap_brand_vs_long_generic():
    assert product_overlap("PAN 40", "Pantoprazole Sodium I.P 40mg (Brand Name : PAN-40)") >= 0.5
    assert product_overlap("Dolo 650", "Thyroxine Sodium Tablets") == 0


def test_real_index_hero_cases():
    idx = Index(INDEX)
    assert idx.check({"product": "Coldrif Syrup", "batch": "SR-13"})["verdict"] == "match"
    assert idx.check({"product": "PAN-40", "batch": "25444650"})["verdict"] == "match"
    assert idx.check({"product": "Coldrif Syrup", "batch": "SR-99"})["verdict"] == "none"


# ---------------------------------------------------------------- parsing
HTML = """<table><tr><td>S.No</td><td>Name of Product</td><td>Batch No</td><td>Manufacturing Date</td><td>Expiry Date</td>
<td>Manufactured By</td><td>NSQ Result</td><td>Reporting Source</td><td>Reporting by Lab/State</td><td>Reporting Month &amp; Year</td></tr>
<tr><td>1</td><td>Diclofenac Tablets</td><td>25T19052</td><td>Feb-2025</td><td>Jan-2027</td><td>Kras Pharma</td><td>Assay</td><td>CDSCO Labs</td><td>CDL, Kolkata</td><td>DEC-2025</td></tr>
<tr><td>2</td><td>Spurious Pan 40</td><td>X1</td><td>NA</td><td>NA</td><td>Unknown</td><td>Spurious (purportedly)</td><td>State</td><td>Haryana</td><td>DEC-2025</td></tr>
<tr><td></td><td>continuation</td><td></td><td></td><td></td><td></td><td></td><td></td><td></td><td></td></tr></table>"""


def test_parse_html_table():
    out = parse_html_tables(HTML, report_month=None, source_url="u")
    assert len(out) == 2  # the blank continuation row is skipped; 'X1' is a (short) real batch code
    r = out[0]
    assert (r["batch_key"], r["mfg"], r["exp"], r["report_month"], r["lab_kind"]) == ("25T19052", "2025-02", "2027-01", "2025-12", "central")


def test_spurious_kind_detected():
    html = HTML.replace(">X1<", ">PN2409X<")
    kinds = {r["batch_key"]: r["kind"] for r in parse_html_tables(html, report_month=None, source_url="u")}
    assert kinds["PN2409X"] == "spurious"


LAYOUT = """S.No   Product/Drug Name        Batch No.    Manufacturing   Expiry     Manufactured By        NSQ Result        Reported by
   1.  Rabeprazole Tablets IP   MT-24E30     05/2024         10/2025    M/s. Martin & Brown    Related           CDL, Kolkata
       20 mg                                                            Bio-Sciences Baddi     Substances
   2.  Norfloxacin Tablets      RNFT-        Oct-24          Sep-26     Revat Laboratories     Dissolution       State Lab
                                016
"""


def test_parse_layout_text_and_wrapped_batch():
    out = parse_layout_text(LAYOUT, report_month="2025-03", source_url="u")
    assert out[0]["batch_key"] == "MT24E30" and out[0]["exp"] == "2025-10"
    assert "20 mg" in out[0]["product"]
    assert out[1]["batch_key"] == "RNFT016"  # 'RNFT-' + '016' joined across lines


def test_month_from_title():
    assert month_from_title("148 Medicine Samples Fail CDSCO Quality Tests in October", "2025-11") == "2025-10"
    assert month_from_title("147 Medicine Samples Fail Tests in January 2026", "2026-02") == "2026-01"
    assert month_from_title("Fail tests in December", "2026-01") == "2025-12"


# ---------------------------------------------------------------- model reply hygiene
def test_parse_json_reply_tolerates_fences_and_drops_empties():
    reply = '```json\n{"quality":"ok","strips":[{"product":"PAN-40","batch":"25444650","exp":"05/2028","confidence":"high"},{"product":"","batch":""}]}\n```'
    out = parse_json_reply(reply)
    assert out["quality"] == "ok" and len(out["strips"]) == 1 and out["strips"][0]["batch"] == "25444650"


def test_parse_json_reply_garbage():
    assert parse_json_reply("sorry, I cannot")["strips"] == []


# ---------------------------------------------------------------- store + alert loop
@pytest.fixture()
def store(tmp_path):
    idx = tmp_path / "index.json"
    idx.write_text(json.dumps([rec("SR-13", "Coldrif Syrup", month="2025-10")]))
    return FileStore(str(tmp_path / "db"), str(idx))


def test_shelf_secret_and_items(store):
    sid, key = store.create_shelf("hi", None)
    assert store.shelf_meta(sid, key) and not store.shelf_meta(sid, "wrong")
    it = store.add_item(sid, {"product": "PAN 40", "batch": "25444650"})
    assert [i["batch_key"] for i in store.items(sid)] == ["25444650"]
    assert store.watchers("25444650")[0]["shelf"] == sid
    store.remove_item(sid, it["id"])
    assert store.items(sid) == [] and store.watchers("25444650") == []


def test_alert_loop_finds_family_once(store):
    sid, _ = store.create_shelf("en", None)
    store.add_item(sid, {"product": "PAN 40 tablets", "batch": "25444650"})
    store.add_item(sid, {"product": "Dolo 650", "batch": "DOBS4567"})
    new = [rec("25444650", "Pantoprazole Sodium (Brand Name : PAN-40)", exp="2028-05", month="2026-10")]
    merged, fresh = ingest.merge([rec("SR-13", "Coldrif Syrup")], new)
    assert len(fresh) == 1 and len(merged) == 2
    alerts = ingest.alerts_for(fresh, store)
    assert len(alerts) == 1 and alerts[0]["shelf"] == sid and alerts[0]["verdict"] == "match"
    store.put(f"S#{sid}", f"A#{fresh[0]['id']}", {"sent": 1})
    assert ingest.alerts_for(fresh, store) == []  # never alerted twice for the same record
    _, again = ingest.merge(merged, new)
    assert again == []  # a list seen before adds nothing


def test_lookalike_watch_triggers_possible(store):
    sid, _ = store.create_shelf("en", None)
    store.add_item(sid, {"product": "Coldrif", "batch": "5R-13"})  # camera read S as 5
    alerts = ingest.alerts_for([rec("SR-13", "Coldrif Syrup")], store)
    assert len(alerts) == 1 and alerts[0]["verdict"] == "possible"


# ---------------------------------------------------------------- API (local store)
@pytest.fixture()
def api(tmp_path, monkeypatch):
    idx = tmp_path / "index.json"
    idx.write_text(json.dumps(INDEX))
    monkeypatch.setenv("STRIPWATCH_LOCAL_DIR", str(tmp_path / "db"))
    monkeypatch.setenv("STRIPWATCH_INDEX", str(idx))
    monkeypatch.delenv("TABLE_NAME", raising=False)
    monkeypatch.delenv("ALERT_FROM", raising=False)
    sys.path.insert(0, os.path.join(ROOT, "backend", "api"))
    import importlib

    import app as api_app
    importlib.reload(api_app)
    api_app.STORE = None
    return api_app


def call(api, method, path, body=None, query=None, headers=None):
    ev = {"rawPath": path, "requestContext": {"http": {"method": method}}, "headers": {"host": "localhost:8000", **(headers or {})},
          "queryStringParameters": query or {}, "body": json.dumps(body) if body is not None else None}
    r = api.handler(ev)
    data = r["body"]
    return r["statusCode"], (json.loads(data) if r["headers"].get("content-type", "").startswith("application/json") and data else data)


def test_api_stats_and_check(api):
    code, s = call(api, "GET", "/api/stats")
    assert code == 200 and s["records"] == len(INDEX) and s["still_in_date"] > 0
    code, c = call(api, "POST", "/api/check", {"items": [{"product": "Coldrif Syrup", "batch": "SR-13"}, {"product": "X", "batch": "ZZ99999"}]})
    assert code == 200 and [r["check"]["verdict"] for r in c["results"]] == ["match", "none"]
    assert c["results"][0]["check"]["record"]["kind"] == "adulterated"


def test_api_shelf_flow(api):
    code, b = call(api, "POST", "/api/shelf", {"items": [{"product": "PAN 40", "batch": "25444650"}]})
    assert code == 400 and b["error"] == "no_consent"
    code, b = call(api, "POST", "/api/shelf", {"items": [{"product": "PAN 40", "batch": "25444650"}], "consent": True, "lang": "ta"})
    assert code == 201 and b["link"].startswith("http://localhost:8000/#/box/")
    sid, key = b["shelf"], b["key"]
    code, g = call(api, "GET", f"/api/shelf/{sid}", query={"k": key})
    assert code == 200 and g["lang"] == "ta" and g["items"][0]["check"]["verdict"] == "match"
    assert call(api, "GET", f"/api/shelf/{sid}", query={"k": "nope"})[0] == 404
    code, it = call(api, "POST", f"/api/shelf/{sid}/items", {"product": "Dolo 650", "batch": "ABC123"}, query={"k": key})
    assert code == 201 and it["check"]["verdict"] == "none"
    assert call(api, "DELETE", f"/api/shelf/{sid}/items/{it['id']}", query={"k": key})[0] == 200


def test_api_rejects_bad_input(api):
    assert call(api, "POST", "/api/read", {"image": "not-base64!!"})[0] == 400
    assert call(api, "POST", "/api/read", {"image": base64.b64encode(b"GIF89a....").decode()})[0] in (400, 502)
    assert call(api, "POST", "/api/shelf", {"items": [{"batch": "1"}], "consent": True, "email": "bad"})[0] == 400
    assert call(api, "GET", "/api/selftest")[0] == 403
    assert call(api, "GET", "/api/nope")[0] == 404


def test_replay_month_alerts_a_box_once(store):
    sid, _ = store.create_shelf("hi", None)
    store.add_item(sid, {"product": "Coldrif", "batch": "SR-13"})
    sent = ingest.replay_month(store, "2025-10", lambda a, s: "app")
    assert [x["shelf"] for x in sent] == [sid]
    assert ingest.replay_month(store, "2025-10", lambda a, s: "app") == []  # never twice


def test_api_replay_needs_token(api, monkeypatch):
    assert call(api, "POST", "/api/admin/replay", {"month": "2025-10"})[0] == 403
    monkeypatch.setenv("SELFTEST_TOKEN", "t0k")
    code, b = call(api, "POST", "/api/shelf", {"items": [{"product": "PAN 40", "batch": "25444650"}], "consent": True})
    code, r = call(api, "POST", "/api/admin/replay", {"month": "2026-10", "shelf": b["shelf"]}, headers={"x-selftest-token": "t0k"})
    assert code == 200 and len(r["alerts"]) == 1 and r["alerts"][0]["verdict"] == "match"
    code, g = call(api, "GET", f"/api/shelf/{b['shelf']}", query={"k": b["key"]})
    assert len(g["alerts"]) == 1
