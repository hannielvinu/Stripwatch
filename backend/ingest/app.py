"""Scheduled ingest (EventBridge Scheduler, daily 06:30 IST): new lists -> index -> alerts."""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from stripwatch_core import ingest, notify  # noqa: E402
from stripwatch_core.store import from_env  # noqa: E402


def handler(event=None, context=None):
    out = ingest.run(from_env(), notify.deliver)
    summary = {k: v for k, v in out.items() if k != "log"}
    print(summary)
    return summary
