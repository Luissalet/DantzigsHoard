"""Family addresses and "Related across the family" for a saved plan.

A saved problem is ``hoard://dantzig/plan/<id>``, a calculation ``hoard://dantzig/run/<id>``; the planner opens both
at ``/#/record/<id>``. A catalog of the configurator is ``hoard://dantzig/catalog/<id>`` and an export
``hoard://dantzig/export/<id>`` (``x-family.open`` in ``faustus-plugin.json``).

On top of the shared routes (:func:`fam_related.install_fastapi`):

* **The question is built here, from the stored record**: the name of the plan and nothing else. ``title`` and
  ``text`` from the browser are ignored; no order, resource, date or result travels.
* **A URI that names no saved plan or calculation asks nothing** (``reason: no_query``): a draft has no address.
* **The scope is imposed** (personal sphere), whatever the page's ``scope`` parameter says, and this app's own items
  are left out.
"""

from __future__ import annotations

import asyncio
import re
from typing import Any, Callable, Optional
from urllib.parse import quote, unquote

from .hoard_link import fam_related

APP = "dantzig"
SCOPE = {"sphere": "personal"}
URI_BASE = "hoard://dantzig/"
KINDS = {"plan": "problem", "run": "run"}          # URI type -> record kind
OPEN_PATH = "/#/record/{id}"
TITLE_CHARS = 120
ID_RE = re.compile(r"^[A-Za-z0-9-]{1,64}$")


def record_uri(record: dict[str, Any]) -> str:
    kind = "run" if record.get("kind") == "run" else "plan"
    return f"{URI_BASE}{kind}/{quote(str(record['id']), safe='')}"


def record_ref(uri: Any) -> Optional[tuple[str, str]]:
    """``(record kind, id)`` named by a plan or run URI; None for anything else."""
    text = str(uri or "").strip().split("#", 1)[0]
    if not text.startswith(URI_BASE):
        return None
    kind, _, ident = text[len(URI_BASE):].partition("/")
    ident = unquote(ident).strip()
    if kind not in KINDS or not ID_RE.match(ident):
        return None
    return KINDS[kind], ident


def _clip(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit].rstrip()


def question_for(load: Callable[[str], dict[str, Any]], uri: Any) -> dict[str, Any]:
    """``{"uri", "title", "text"}`` asked for this record: the plan's name. Nothing for an unknown one."""
    ref = record_ref(uri)
    record = None
    if ref:
        try:
            record = load(ref[1])
        except Exception:  # noqa: BLE001 - an unknown id asks nothing
            record = None
    if not isinstance(record, dict) or record.get("kind") != (ref[0] if ref else None):
        return {"uri": None, "title": None, "text": None}
    return {"uri": record_uri(record), "title": _clip(record.get("name"), TITLE_CHARS) or None, "text": None}


def install(app: Any, load: Callable[[str], dict[str, Any]]) -> dict[str, Any]:
    """The shared routes (open, element) plus this app's own ``GET /api/family/related`` ahead of the shared one."""
    from starlette.responses import JSONResponse

    installed = fam_related.install_fastapi(app, scope=SCOPE, exclude_app=APP)

    async def related_route(request: Any) -> Any:
        q = request.query_params
        try:
            limit = int(q.get("limit") or fam_related.DEFAULT_LIMIT)
        except ValueError:
            limit = fam_related.DEFAULT_LIMIT
        asked = await asyncio.to_thread(question_for, load, q.get("uri"))
        body = await asyncio.to_thread(fam_related.related, uri=asked["uri"], title=asked["title"], text=asked["text"],
                                       scope=SCOPE, exclude_app=APP, limit=limit)
        return JSONResponse(body, headers={"Cache-Control": "no-store"})

    routes = app.router.routes
    before = len(routes)
    app.add_route(fam_related.RELATED_PATH, related_route, methods=["GET"], include_in_schema=False)
    ours = routes[before:]
    del routes[before:]
    routes[0:0] = ours                  # ahead of the shared route of the same path
    return {**installed, "question": "plan name", "scope": SCOPE}