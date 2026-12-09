"""Exchange workshop references with the shared project app."""

from pathlib import Path
from urllib.parse import quote, unquote

from . import orders, service
from .hoard_link import family

ATLAS_PROJECT = "hoard://atlas/project/"
ATLAS_FILE = "hoard://atlas/file/"


def _call(tool, arguments):
    reply = family.call("atlas", tool, arguments, timeout=4.0)
    result = reply.get("result")
    return result if reply.get("ok") and isinstance(result, dict) and result.get("ok") else None


def project_draft(project_id: str) -> dict:
    answer = _call("atlas_project", {"project_id": project_id})
    if not answer:
        return {"ok": False}
    project = answer["project"]
    return {"ok": True, "draft": {
        "name": project["name"], "source_uri": ATLAS_PROJECT + quote(project["id"], safe=""),
        "unit": "min", "family_change": 0, "horizon": None, "objective": "tardiness_then_makespan",
        "resources": [], "jobs": [],
    }}


def file_draft(file_id: str) -> dict:
    answer = _call("atlas_file_resolve", {"file_id": file_id})
    if not answer or not answer["file"].get("exists"):
        return {"ok": False}
    file = answer["file"]
    path = Path(file["path"])
    try:
        data = path.read_bytes()
    except OSError:
        return {"ok": False}
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("cp1252")
    draft = orders.import_csv(text, file.get("title") or path.stem)
    draft["source_uri"] = ATLAS_FILE + quote(file["id"], safe="")
    return {"ok": True, "draft": draft}


def publish_project(record_id: str) -> dict:
    record = service.load(record_id)
    if record["kind"] not in {"problem", "run", "catalog", "config_run", "comparison"}:
        raise KeyError(record_id)
    source = record.get("source_uri") or (record.get("problem") or {}).get("source_uri") or ""
    if source.startswith(ATLAS_PROJECT):
        project_id = unquote(source[len(ATLAS_PROJECT):])
    elif source.startswith(ATLAS_FILE):
        located = _call("atlas_file_resolve", {"file_id": unquote(source[len(ATLAS_FILE):])})
        if not located:
            return {"ok": False}
        project_id = located["file"]["project_id"]
    else:
        created = _call("atlas_project_create", {
            "name": record["name"], "owner": "dantzig", "request_id": "dantzig:record:" + record_id,
        })
        if not created:
            return {"ok": False}
        project_id = created["project"]["id"]

    linked = _call("atlas_family_reference_save", {
        "project_id": project_id, "uri": record["uri"], "title": record["name"],
    })
    return {"ok": linked is not None, "uri": ATLAS_PROJECT + quote(project_id, safe="")}
