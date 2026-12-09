"""Optional background comparison of local record addresses with central memory."""

import os
import threading
import time

from .hoard_link import fam_know

_LOCK = threading.Lock()
_CHECKED = {}
_COUNTS = {"matched": 0, "missing": 0, "failed": 0}
_pending = False


def backend():
    return "shadow" if os.environ.get("DANTZIG_KNOWLEDGE_BACKEND") == "shadow" else "local"


def status():
    with _LOCK:
        return {"backend": backend(), "answers_from": "local", "pending": _pending, **_COUNTS}


def observe(uri):
    """Compare an address only. The local read returns before the comparison completes."""
    global _pending
    if not uri or backend() != "shadow":
        return
    with _LOCK:
        now = time.monotonic()
        if _pending or _CHECKED.get(uri, 0) > now:
            return
        _pending = True
    try:
        threading.Thread(target=_check, args=(uri,), name="dantzig-knowledge", daemon=True).start()
    except RuntimeError:
        with _LOCK:
            _pending = False


def _check(uri):
    global _pending
    outcome = "failed"
    try:
        reply = fam_know.get(uri, scope={"sphere": "personal"}, timeout_s=3.0)
        if reply.get("ok") and not reply.get("cached"):
            result = reply.get("result") or {}
            if uri in result.get("missing", ()):
                outcome = "missing"
            elif any(card.get("uri") == uri for card in result.get("items", ())):
                outcome = "matched"
    finally:
        with _LOCK:
            _COUNTS[outcome] += 1
            _CHECKED.pop(uri, None)
            if len(_CHECKED) >= 128:
                del _CHECKED[next(iter(_CHECKED))]
            _CHECKED[uri] = time.monotonic() + (5 if outcome == "failed" else 60)
            _pending = False
