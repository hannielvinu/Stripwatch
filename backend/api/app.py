"""HTTP API for Stripwatch (AWS Lambda behind API Gateway HTTP API, routed by CloudFront at /api/*).

Routes
  GET    /api/stats                      live numbers for the home page
  POST   /api/read                       photo -> strips read by Bedrock -> verdict for each
  POST   /api/check                      typed medicines -> verdicts
  POST   /api/shelf                      save a medicine box to watch (optional email)
  GET    /api/shelf/{id}?k=KEY           the box, re-checked now, plus past alerts
  POST   /api/shelf/{id}/items?k=KEY     add one medicine
  DELETE /api/shelf/{id}/items/{item}?k= remove one medicine
  GET    /api/verify?s=ID&t=TOKEN        confirm the email address for alerts
  POST   /api/speak                      text -> MP3 (Amazon Polly, en-IN / hi-IN)
  GET    /api/selftest                   deploy check (needs the x-selftest-token header)
"""
from __future__ import annotations

import base64
import json
import os
import re
import secrets
import sys
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from stripwatch_core import notify, reader  # noqa: E402
from stripwatch_core.ingest import check_shelf_now, replay_month  # noqa: E402
from stripwatch_core.normalize import months_between  # noqa: E402
from stripwatch_core.store import from_env, hash_secret  # noqa: E402

STORE = None
LANGS = ("en", "hi", "ta")
MAX_IMAGE = 4_500_000
EMAIL_RX = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")


def store():
    global STORE
    if STORE is None:
        STORE = from_env()
    return STORE


def resp(status: int, body, headers: dict | None = None, binary: bool = False):
    h = {"content-type": "application/json; charset=utf-8", "cache-control": "no-store",
         "x-content-type-options": "nosniff"}
    h.update(headers or {})
    if binary:
        return {"statusCode": status, "headers": h, "body": base64.b64encode(body).decode(), "isBase64Encoded": True}
    return {"statusCode": status, "headers": h, "body": json.dumps(body, ensure_ascii=False, default=str)}


def err(status: int, code: str, msg: str):
    return resp(status, {"error": code, "message": msg})


def body_json(event) -> dict:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def site_url(event) -> str:
    if os.environ.get("SITE_URL"):
        return os.environ["SITE_URL"].rstrip("/")
    h = event.get("headers") or {}
    host = h.get("x-forwarded-host") or h.get("host") or "localhost"
    proto = h.get("x-forwarded-proto") or ("http" if host.startswith("localhost") or host.startswith("127.") else "https")
    return f"{proto}://{host}"


def current_month() -> str:
    return time.strftime("%Y-%m", time.gmtime(time.time() + 5.5 * 3600))  # IST


# ------------------------------------------------------------------ handlers

def h_stats(event, _):
    idx, meta = store().index()
    recs = store()._cache.get("records", [])
    today = current_month()
    in_date = sum(1 for r in recs if r.get("exp") and months_between(today, r["exp"]) >= 0)
    months = sorted({r["report_month"] for r in recs if r.get("report_month")})
    return resp(200, {"records": len(recs), "batches": len(idx.by_key), "still_in_date": in_date, "month": today,
                      "first_list": months[0] if months else None, "latest_list": months[-1] if months else None,
                      "last_checked": meta.get("last_run"), "official_reachable": meta.get("official_reachable")},
                {"cache-control": "public, max-age=300"})


def _check_items(items: list) -> list:
    idx, _ = store().index()
    out = []
    for it in items[:20]:
        if not isinstance(it, dict):
            continue
        item = {k: str(it.get(k) or "")[:120] for k in ("product", "batch", "exp", "mfg", "maker", "confidence")}
        out.append({**item, "check": idx.check(item)})
    return out


def h_read(event, _):
    data = body_json(event)
    try:
        image = base64.b64decode(data.get("image", ""), validate=True)
    except Exception:  # noqa: BLE001
        return err(400, "bad_image", "Send the photo as base64 JPEG/PNG/WebP.")
    if not image or len(image) > MAX_IMAGE:
        return err(413, "image_size", "Photo is empty or too large (max 4.5 MB).")
    try:
        out = reader.read_strips(image)
    except ValueError as e:
        return err(400, "bad_image", str(e))
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        return err(502, "reader_unavailable", f"Could not read the photo right now ({type(e).__name__}). You can type the batch code instead.")
    return resp(200, {"quality": out["quality"], "strips": _check_items(out["strips"]), "model": out.get("model"), "ms": out.get("ms")})


def h_check(event, _):
    data = body_json(event)
    items = data.get("items") if isinstance(data.get("items"), list) else [data]
    return resp(200, {"results": _check_items(items)})


def h_shelf_create(event, _):
    data = body_json(event)
    lang = data.get("lang") if data.get("lang") in LANGS else "en"
    email = (data.get("email") or "").strip()
    if email and not EMAIL_RX.match(email):
        return err(400, "bad_email", "That email address does not look right.")
    items = [i for i in (data.get("items") or []) if isinstance(i, dict) and (i.get("batch") or "").strip()][:40]
    if not items:
        return err(400, "no_items", "Add at least one medicine with its batch code.")
    if not data.get("consent"):
        return err(400, "no_consent", "Please agree to let Stripwatch keep these medicine details to watch them.")
    s = store()
    shelf_id, key = s.create_shelf(lang, email or None)
    for it in items:
        s.add_item(shelf_id, it)
    link = f"{site_url(event)}/#/box/{shelf_id}.{key}"
    email_status = "none"
    if email:
        email_status = send_verification(event, shelf_id, email, lang, link)
    return resp(201, {"shelf": shelf_id, "key": key, "link": link, "email": email_status,
                      "items": check_shelf_now(s, shelf_id)})


def send_verification(event, shelf_id: str, email: str, lang: str, link: str) -> str:
    token = secrets.token_urlsafe(12)
    s = store()
    meta = s.get(f"S#{shelf_id}", "META") or {}
    meta.update(verify_hash=hash_secret(token))
    s.put(f"S#{shelf_id}", "META", {k: v for k, v in meta.items() if k not in ("pk", "sk")})
    if not os.environ.get("ALERT_FROM"):
        return "not_configured"
    url = f"{site_url(event)}/api/verify?s={shelf_id}&t={token}"
    subj = {"en": "Confirm your Stripwatch alerts", "hi": "स्ट्रिपवॉच अलर्ट की पुष्टि करें", "ta": "ஸ்ட்ரிப்வாட்ச் எச்சரிக்கைகளை உறுதிப்படுத்தவும்"}[lang]
    txt = {"en": "Tap the button to get an email if a medicine in your box appears on a government failed-batch list.",
           "hi": "बटन दबाएँ: अगर आपके डिब्बे की कोई दवा सरकार की फेल सूची में आई तो आपको ईमेल मिलेगा।",
           "ta": "உங்கள் மருந்துப் பெட்டியில் உள்ள மருந்து அரசின் தோல்விப் பட்டியலில் வந்தால் மின்னஞ்சல் பெற, பொத்தானைத் தட்டவும்."}[lang]
    try:
        notify.send_email(email, subj, txt, url)
        return "sent"
    except Exception as e:  # noqa: BLE001  e.g. SES sandbox: recipient not verified yet
        print("verification email failed:", repr(e))
        return "pending"


def _auth(event, shelf_id):
    q = event.get("queryStringParameters") or {}
    key = q.get("k") or (event.get("headers") or {}).get("x-shelf-key", "")
    return store().shelf_meta(shelf_id, key)


def h_shelf_get(event, params):
    meta = _auth(event, params["id"])
    if not meta:
        return err(404, "not_found", "This medicine box link is not valid.")
    s = store()
    alerts = [{"record": json.loads(a["record"]), "verdict": a["verdict"], "sent": a["sent"], "channel": a.get("channel")}
              for a in s.query(f"S#{params['id']}", "A#")]
    _, imeta = s.index()
    return resp(200, {"shelf": params["id"], "lang": meta.get("lang", "en"), "email": bool(meta.get("email")),
                      "email_verified": bool(meta.get("email_verified")), "items": check_shelf_now(s, params["id"]),
                      "alerts": alerts, "last_checked": imeta.get("last_run")})


def h_item_add(event, params):
    if not _auth(event, params["id"]):
        return err(404, "not_found", "This medicine box link is not valid.")
    data = body_json(event)
    if not (data.get("batch") or "").strip():
        return err(400, "no_batch", "A batch code is needed to watch a medicine.")
    try:
        it = store().add_item(params["id"], data)
    except ValueError as e:
        return err(400, "full", str(e))
    idx, _ = store().index()
    return resp(201, {**it, "check": idx.check(it)})


def h_item_delete(event, params):
    if not _auth(event, params["id"]):
        return err(404, "not_found", "This medicine box link is not valid.")
    store().remove_item(params["id"], params["item"])
    return resp(200, {"ok": True})


def h_verify(event, _):
    q = event.get("queryStringParameters") or {}
    s = store()
    meta = s.get(f"S#{q.get('s', '')}", "META")
    ok = bool(meta and meta.get("verify_hash") and secrets.compare_digest(meta["verify_hash"], hash_secret(q.get("t", ""))))
    if ok:
        meta["email_verified"] = True
        meta.pop("verify_hash", None)
        s.put(meta["pk"], "META", {k: v for k, v in meta.items() if k not in ("pk", "sk")})
    return {"statusCode": 302, "headers": {"location": f"{site_url(event)}/#/verified/{'ok' if ok else 'fail'}"}, "body": ""}


def h_speak(event, _):
    data = body_json(event)
    text, lang = str(data.get("text") or "")[:400], data.get("lang") if data.get("lang") in LANGS else "en"
    if not text.strip():
        return err(400, "no_text", "Nothing to say.")
    try:
        audio, _ = notify.speak(text, lang, os.environ.get("DATA_BUCKET"))
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        return err(502, "voice_unavailable", type(e).__name__)
    if audio is None:
        return err(404, "no_voice", "No server voice for this language; the app uses the phone's voice.")
    return resp(200, audio, {"content-type": "audio/mpeg", "cache-control": "public, max-age=86400"}, binary=True)


def h_selftest(event, _):
    token = os.environ.get("SELFTEST_TOKEN")
    if not token or (event.get("headers") or {}).get("x-selftest-token") != token:
        return err(403, "forbidden", "selftest token required")
    out = {}
    idx, meta = store().index()
    out["index"] = {"batches": len(idx.by_key), "coldrif_SR13": idx.check({"product": "Coldrif syrup", "batch": "SR-13"})["verdict"]}
    try:
        import boto3

        models = [m.strip() for m in os.environ.get("BEDROCK_MODELS", reader.DEFAULT_MODELS).split(",") if m.strip()]
        br = boto3.client("bedrock-runtime")
        for m in models:
            try:
                r = br.converse(modelId=m, messages=[{"role": "user", "content": [{"text": "Reply with the single word OK"}]}],
                                inferenceConfig={"maxTokens": 5, "temperature": 0})
                out["bedrock"] = {"model": m, "reply": r["output"]["message"]["content"][0]["text"]}
                break
            except Exception as e:  # noqa: BLE001
                out.setdefault("bedrock_tried", []).append(f"{m}: {type(e).__name__}")
    except Exception as e:  # noqa: BLE001
        out["bedrock_error"] = repr(e)
    try:
        audio, key = notify.speak("Stripwatch voice check", "en", os.environ.get("DATA_BUCKET"))
        out["polly"] = {"bytes": len(audio or b""), "cached_as": key}
    except Exception as e:  # noqa: BLE001
        out["polly_error"] = repr(e)
    out["ses_from"] = os.environ.get("ALERT_FROM") or "not configured"
    return resp(200, out)


def h_replay(event, _):
    """Presenter-only: replay a real published monthly list through the alert loop (token required)."""
    token = os.environ.get("SELFTEST_TOKEN")
    if not token or (event.get("headers") or {}).get("x-selftest-token") != token:
        return err(403, "forbidden", "presenter token required")
    data = body_json(event)
    month = str(data.get("month") or "")
    if not re.match(r"^\d{4}-\d{2}$", month):
        return err(400, "bad_month", "month must be YYYY-MM")
    shelf = data.get("shelf") if re.match(r"^[0-9a-f]{12}$", str(data.get("shelf") or "")) else None
    sent = replay_month(store(), month, notify.deliver, shelf)
    return resp(200, {"month": month, "alerts": sent})


ROUTES = [
    ("GET", re.compile(r"^/api/stats$"), h_stats),
    ("POST", re.compile(r"^/api/read$"), h_read),
    ("POST", re.compile(r"^/api/check$"), h_check),
    ("POST", re.compile(r"^/api/shelf$"), h_shelf_create),
    ("GET", re.compile(r"^/api/shelf/(?P<id>[0-9a-f]{12})$"), h_shelf_get),
    ("POST", re.compile(r"^/api/shelf/(?P<id>[0-9a-f]{12})/items$"), h_item_add),
    ("DELETE", re.compile(r"^/api/shelf/(?P<id>[0-9a-f]{12})/items/(?P<item>[0-9a-f]{12})$"), h_item_delete),
    ("GET", re.compile(r"^/api/verify$"), h_verify),
    ("POST", re.compile(r"^/api/speak$"), h_speak),
    ("GET", re.compile(r"^/api/selftest$"), h_selftest),
    ("POST", re.compile(r"^/api/admin/replay$"), h_replay),
]


def handler(event, context=None):
    method = (event.get("requestContext", {}).get("http", {}).get("method") or event.get("httpMethod") or "GET").upper()
    path = event.get("rawPath") or event.get("path") or "/"
    for m, rx, fn in ROUTES:
        mm = rx.match(path)
        if mm and m == method:
            try:
                return fn(event, mm.groupdict())
            except Exception:  # noqa: BLE001
                traceback.print_exc()
                return err(500, "server_error", "Something went wrong. Please try again.")
    return err(404, "no_route", f"{method} {path}")
