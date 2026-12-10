"""Answer related-item queries from an immutable record's name."""

from __future__ import annotations

import asyncio
import re
import sqlite3
from urllib.parse import unquote

from starlette.responses import JSONResponse

from . import service
from .hoard_link import fam_related

APP = "dantzig"
SCOPE = {"sphere": "personal"}
URI_BASE = "hoard://dantzig/"
KINDS = {uri_type: kind for kind, uri_type in service.ADDRESS_TYPES.items() if kind != "export"}
OPEN_PATH = "/#/record/{id}"
ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")


def record_uri(record):
    return service.record_uri(record["kind"], record["id"])


def question_for(uri):
    if not uri or not uri.startswith(URI_BASE):
        return None, None
    uri_type, _, raw_id = uri[len(URI_BASE):].split("#", 1)[0].partition("/")
    kind, key = KINDS.get(uri_type), unquote(raw_id)
    if kind is None or not ID_RE.fullmatch(key):
        return None, None
    try:
        title = service.record_name(key, kind)
    except KeyError:
        return None, None
    title = " ".join((title or "").split())[:fam_related.MAX_TITLE_CHARS]
    if len(fam_related.distinctive_terms(title)) < 2:
        return None, None
    return service.record_uri(kind, key), title


def install(app):
    # The shared component and the legacy open relay are also served here.
    fam_related.install_fastapi(app, scope=lambda _: fam_related.DECLINE, exclude_app=APP)

    async def related_route(request):
        params = request.query_params
        try:
            limit = int(params.get("limit", fam_related.DEFAULT_LIMIT))
        except ValueError:
            limit = fam_related.DEFAULT_LIMIT
        headers = {"Cache-Control": "no-store"}
        try:
            uri, title = await asyncio.to_thread(question_for, params.get("uri"))
        except (OSError, ValueError, sqlite3.Error):
            return JSONResponse({"ok": False, "items": [], "reason": "error"}, headers=headers)
        body = await asyncio.to_thread(
            fam_related.related, uri=uri, title=title, scope=getattr(fam_related, "ALL_SCOPE", SCOPE), exclude_app=APP,
            limit=limit, timeout_s=3.0,
        )
        # Related items open by URI through the shared resolver. The result list need not expose raw app URLs.
        if body.get("apps"):
            body = {**body, "apps": [{**row, "url": ""} for row in body["apps"]]}
        return JSONResponse(body, headers=headers)

    app.add_route(fam_related.RELATED_PATH, related_route, methods=["GET"], include_in_schema=False)
    app.router.routes.insert(0, app.router.routes.pop())
