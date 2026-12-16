"""Read and publish stable record references in central memory."""

import os
import threading
import time
from urllib.parse import unquote, urlsplit

from . import service
from .hoard_link import fam_know

SCOPE = {"sphere": "personal"}
PUBLISHED_KINDS = frozenset({"problem", "run", "catalog", "config_run", "comparison"})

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


OFFLINE = frozenset({"hub_down", "app_down", "app_missing", "tool_missing"})


def outage(answer) -> str:
    """Why central memory gave no answer: ``stopped``, ``timeout``, ``indexing`` or ``error``."""
    kind = answer.get("kind")
    if kind in OFFLINE:
        return "stopped"
    return {"timeout": "timeout", "not_available": "indexing"}.get(kind, "error")


def search_family(query: str, offset: int = 0) -> dict:
    query = query.strip()
    if not query:
        return {"ok": True, "items": [], "next_offset": None}
    limit = 20
    answer = fam_know.recall(query, offset=offset, granularity="document", limit=limit, timeout_s=4.0)
    if not answer.get("ok"):
        return {"ok": False, "reason": outage(answer), "items": [], "next_offset": None}
    data = answer["result"]
    items = []
    for hit in data.get("hits", []):
        uri = hit.get("uri")
        if not isinstance(uri, str) or not uri.startswith("hoard://"):
            continue
        address = urlsplit(uri)
        title = hit.get("title") or uri
        meta = hit["meta"] if isinstance(hit.get("meta"), dict) else {}
        entry = {"uri": uri, "title": title, "app": address.netloc,
                 "locator": hit.get("locator"), "snippet": hit.get("snippet")}
        if address.netloc == "atlas":
            kind, _, key = address.path.lstrip("/").partition("/")
            names = (title, meta.get("filename") or "", meta.get("path") or "")
            if kind == "file" and any(isinstance(name, str) and name.strip().casefold().endswith(".csv") for name in names):
                entry["draft_file"] = unquote(key)
        items.append(entry)
    return {"ok": True, "items": items, "cached": bool(answer.get("cached")),
            "next_offset": offset + limit if data.get("has_more") else None}


def memory_status(record_id: str) -> dict:
    record = service.load(record_id)
    answer = fam_know.get(record["uri"], scope=SCOPE, timeout_s=4.0)
    if not answer.get("ok"):
        return {"ok": False, "reason": outage(answer)}
    items = (answer.get("result") or {}).get("items", [])
    card = next((item for item in items if item.get("uri") == record["uri"]), None)
    return {"ok": True, "title": card.get("title") if card else None,
            "cached": bool(answer.get("cached"))}


def publish(record_id: str) -> dict:
    record = service.load(record_id)
    if record["kind"] not in PUBLISHED_KINDS:
        raise KeyError(record_id)
    kind = service.ADDRESS_TYPES[record["kind"]]
    result = record.get("result") or {}
    meta = {}
    if record["kind"] == "run":
        meta = {key: result[key] for key in ("status", "makespan", "weighted_tardiness", "unit") if key in result}
    elif record["kind"] == "comparison":
        meta = {"changed_jobs": len(record["changes"])}
    item = {
        "uri": record["uri"], "kind": kind, "title": record["name"],
        "scope": SCOPE, "by_app": "dantzig", "meta": meta,
        "source": {"id": record_id},
    }
    answer = fam_know.remember(item, idempotency_key="dantzig:record:" + record_id, timeout_s=4.0)
    published = {"ok": bool(answer.get("ok")), "queued": bool(answer.get("queued")), "uri": record["uri"]}
    return published if published["ok"] else {**published, "reason": outage(answer)}
