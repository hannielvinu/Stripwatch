"""Scheduled ingest (EventBridge Scheduler, daily 06:30 IST): new lists -> index -> alerts."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from stripwatch_core import ingest, notify  # noqa: E402
from stripwatch_core.store import from_env  # noqa: E402


def send(alert: dict, shelf: dict) -> str:
    """Email the family if they confirmed an address; otherwise the alert waits in their box link."""
    lang = shelf.get("lang", "en")
    subject, text = notify.alert_text(alert["record"], alert["item"], lang)
    if shelf.get("email") and shelf.get("email_verified") and os.environ.get("ALERT_FROM"):
        site = os.environ.get("SITE_URL", "").rstrip("/")
        try:
            notify.send_email(shelf["email"], subject, text, f"{site}/#/box/{alert['shelf']}.{shelf.get('link_key', '')}", alert["record"].get("source_url"))
            return "email"
        except Exception as e:  # noqa: BLE001
            print("email failed", repr(e))
    return "app"


def handler(event=None, context=None):
    out = ingest.run(from_env(), send)
    print({k: v for k, v in out.items() if k != "log"})
    return {k: v for k, v in out.items() if k != "log"}
