"""Read medicine strips from a photo with a multimodal model on Amazon Bedrock.

The model only transcribes what is printed (name, batch, dates, maker). It never decides whether a
medicine is on a list: match.py does that deterministically.

Backends
  bedrock (production): Converse API, Amazon Nova. Model IDs are tried in order until one works
                        in the account/region, so the same code runs wherever Nova is enabled.
  gemini  (local dev and the pre-deploy accuracy check only): same prompt, Google's API.
"""
from __future__ import annotations

import base64
import json
import os
import re
import time

PROMPT = """You are reading printed text on Indian medicine packs (blister strips, bottles, cartons) in a photo.
For EVERY separate medicine pack you can see, transcribe exactly what is printed:
- product: brand name and strength as printed (e.g. "PAN-40", "Dolo 650"); add the generic name if printed
- batch: the batch / lot code exactly as printed, after labels like "B.No.", "Batch No.", "Lot" (keep letters, digits, - and /; do not guess hidden characters)
- mfg: manufacturing date as printed (e.g. "03/2025", "MAR.25")
- exp: expiry date as printed
- maker: manufacturer name if visible
- confidence: "high" if every character of the batch is clearly legible, "medium" if one character is uncertain, "low" otherwise
Also report image quality for the whole photo as one of: "ok", "blurry", "too_far", "too_dark", "no_medicine".
Return ONLY JSON, no prose:
{"quality":"ok","strips":[{"product":"","batch":"","mfg":"","exp":"","maker":"","confidence":"high"}]}
Use "" for anything not printed or not legible. Never invent a batch code."""

DEFAULT_MODELS = "apac.amazon.nova-lite-v1:0,global.amazon.nova-2-lite-v1:0,amazon.nova-lite-v1:0,apac.amazon.nova-pro-v1:0"
_working_model: str | None = None


def parse_json_reply(text: str) -> dict:
    """Pull the JSON object out of a model reply (tolerates ```json fences and stray prose)."""
    text = text.strip()
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {"quality": "unreadable", "strips": []}
    try:
        data = json.loads(m.group(0))
    except json.JSONDecodeError:
        return {"quality": "unreadable", "strips": []}
    strips = []
    for s in data.get("strips") or []:
        if not isinstance(s, dict):
            continue
        clean = {k: str(s.get(k) or "").strip()[:80] for k in ("product", "batch", "mfg", "exp", "maker")}
        clean["confidence"] = s.get("confidence") if s.get("confidence") in ("high", "medium", "low") else "low"
        if clean["batch"] or clean["product"]:
            strips.append(clean)
    q = data.get("quality") if data.get("quality") in ("ok", "blurry", "too_far", "too_dark", "no_medicine") else "ok"
    return {"quality": q, "strips": strips[:12]}


def _image_format(b: bytes) -> str:
    if b[:3] == b"\xff\xd8\xff":
        return "jpeg"
    if b[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if b[:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "webp"
    raise ValueError("unsupported image type")


def read_bedrock(image: bytes) -> dict:
    import boto3
    from botocore.exceptions import ClientError

    global _working_model
    client = boto3.client("bedrock-runtime", region_name=os.environ.get("BEDROCK_REGION") or None)
    models = [_working_model] if _working_model else [m.strip() for m in os.environ.get("BEDROCK_MODELS", DEFAULT_MODELS).split(",") if m.strip()]
    last = None
    for model in models:
        try:
            t0 = time.time()
            r = client.converse(
                modelId=model,
                messages=[{"role": "user", "content": [
                    {"image": {"format": _image_format(image), "source": {"bytes": image}}},
                    {"text": PROMPT}]}],
                inferenceConfig={"maxTokens": 1200, "temperature": 0},
            )
            text = "".join(c.get("text", "") for c in r["output"]["message"]["content"])
            _working_model = model
            out = parse_json_reply(text)
            out.update(model=model, ms=int((time.time() - t0) * 1000), usage=r.get("usage", {}))
            return out
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code", "")
            last = f"{model}: {code}"
            if code in ("ValidationException", "AccessDeniedException", "ResourceNotFoundException"):
                continue  # model not enabled here: try the next one
            raise
    raise RuntimeError(f"no Bedrock model available ({last})")


def read_gemini(image: bytes, model: str = "gemini-2.5-flash") -> dict:
    """Dev/eval only. The API key is supplied by the environment's network proxy."""
    import urllib.request

    body = {"contents": [{"parts": [{"inline_data": {"mime_type": "image/" + _image_format(image), "data": base64.b64encode(image).decode()}},
                                    {"text": PROMPT}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json"}}
    req = urllib.request.Request(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                                 data=json.dumps(body).encode(), headers={"Content-Type": "application/json",
                                                                          "x-goog-api-key": os.environ.get("GEMINI_API_KEY", "proxy")})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=90) as r:
        data = json.loads(r.read())
    text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
    out = parse_json_reply(text)
    out.update(model=model, ms=int((time.time() - t0) * 1000))
    return out


def read_strips(image: bytes) -> dict:
    backend = os.environ.get("STRIPWATCH_READER", "bedrock")
    if backend == "gemini":
        return read_gemini(image)
    return read_bedrock(image)
