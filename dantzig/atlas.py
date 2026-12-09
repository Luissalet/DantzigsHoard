"""Exchange workshop references with the shared project app."""

from hashlib import sha256
from itertools import count
import json
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from urllib.parse import quote, unquote

from . import orders, service
from .models import Problem
from .hoard_link import family

ATLAS_PROJECT = "hoard://atlas/project/"
ATLAS_FILE = "hoard://atlas/file/"


def _call(tool, arguments):
    reply = family.call("atlas", tool, arguments, timeout=4.0)
    result = reply.get("result")
    return result if reply.get("ok") and isinstance(result, dict) and result.get("ok") else None


def projects(query: str = "") -> dict:
    answer = _call("atlas_projects", {"query": query})
    if not answer:
        return {"ok": False, "items": []}
    return {"ok": True, "items": [
        {"id": row["id"], "name": row["name"], "uri": ATLAS_PROJECT + quote(row["id"], safe="")}
        for row in answer["projects"]
    ]}


def order_files(project_id: str, query: str = "", offset: int = 0, file_format: str = "csv") -> dict:
    page_size = 100
    suffix = "." + file_format
    answer = _call("atlas_files_search", {"project_id": project_id, "query": (query + " " + suffix).strip(),
                                        "availability": "present", "limit": page_size, "offset": offset})
    if not answer:
        return {"ok": False, "items": [], "next_offset": None}
    items = []
    for row in answer["files"]:
        path = Path(row.get("relative_path") or row["path"])
        if path.suffix.casefold() == suffix:
            items.append({"id": row["id"], "name": row.get("title") or path.name,
                          "uri": row.get("uri") or ATLAS_FILE + quote(row["id"], safe="")})
    return {"ok": True, "items": items, "next_offset": offset + page_size if answer.get("has_more") else None}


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
    address = ATLAS_FILE + quote(file["id"], safe="")
    if path.suffix.casefold() == ".json":
        try:
            draft = Problem.model_validate_json(text).model_dump()
        except ValueError:
            return {"ok": False, "reason": "invalid_problem_json"}
        sources = list(dict.fromkeys([draft["source_uri"], *draft["additional_sources"]]))
        draft["additional_sources"] = [source for source in sources if source and source != address]
        draft["source_uri"] = address
        return {"ok": True, "draft": draft, "format": "json"}

    draft = orders.import_csv(text, file.get("title") or path.stem)
    draft["source_uri"] = address
    return {"ok": True, "draft": draft}


def append_orders(file_id: str, draft: dict) -> dict:
    response = file_draft(file_id)
    if not response["ok"]:
        return response

    if response.get("format") == "json":
        raise ValueError("Para añadir pedidos al borrador, elige un CSV de pedidos.")
    incoming = response["draft"]
    current_jobs = draft.get("jobs", [])
    occupied = {job["id"] for job in current_jobs}
    reserved = occupied | {job["id"] for job in incoming["jobs"]}
    renamed = {}
    for job in incoming["jobs"]:
        identifier = job["id"]
        if identifier in occupied:
            for index in count(2):
                new_id = f"{identifier} ({index})"
                if new_id not in reserved:
                    reserved.add(new_id)
                    renamed[identifier] = new_id
                    break

    new_jobs = [
        {**job, "id": renamed.get(job["id"], job["id"]),
         "after": [renamed.get(parent, parent) for parent in job["after"]]}
        for job in incoming["jobs"]
    ]
    address = incoming["source_uri"]
    primary = draft.get("source_uri") or address
    sources = list(dict.fromkeys([*draft.get("additional_sources", []), address]))
    merged = {
        **draft,
        "resources": list(dict.fromkeys([*draft.get("resources", []), *incoming["resources"]])),
        "jobs": [*current_jobs, *new_jobs],
        "source_uri": primary,
        "additional_sources": [source for source in sources if source != primary],
    }
    return {"ok": True, "draft": merged, "added": len(new_jobs), "file_unit": incoming["unit"]}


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


def publish_csv(record_id: str) -> dict:
    table = service.record_csv(record_id)
    return _publish_file(record_id, Path(table["filename"]).stem, "csv", table["csv"].encode("utf-8-sig"))


def publish_problem(record_id: str) -> dict:
    record = service.load(record_id)
    if record["kind"] == "run":
        problem = record["problem"]
    elif record["kind"] == "problem":
        problem = {key: value for key, value in record.items() if key not in {"id", "kind", "uri"}}
    else:
        raise KeyError(record_id)
    content = json.dumps(problem, ensure_ascii=False, indent=2) + "\n"
    return _publish_file(record_id, "plan", "json", content.encode("utf-8"))


def _publish_file(record_id: str, stem: str, extension: str, data: bytes) -> dict:
    project = publish_project(record_id)
    if not project.get("uri"):
        return {"ok": False}
    project_id = unquote(project["uri"][len(ATLAS_PROJECT):])
    folder = _call("atlas_location", {"project_id": project_id, "area": "hoard", "app": "dantzig"})
    if not folder:
        return {"ok": False}
    fingerprint = sha256(data).hexdigest()[:12]
    base = f"{stem}-{record_id}-{fingerprint}"
    staging = None
    try:
        for index in count(1):
            filename = base + (f"-{index}" if index > 1 else "") + "." + extension
            destination = Path(folder["path"]) / filename
            if destination.exists():
                if destination.read_bytes() == data:
                    break
                continue
            with NamedTemporaryFile(dir=destination.parent, suffix=".tmp", delete=False) as handle:
                staging = Path(handle.name)
                handle.write(data)
            staging.replace(destination)
            break
    except OSError:
        return {"ok": False, "reason": "write_failed", "project_uri": project["uri"]}
    finally:
        if staging:
            staging.unlink(missing_ok=True)

    result = _call("atlas_file_register", {
        "project_id": project_id,
        "relative_path": PurePosixPath(folder["relative_path"], filename).as_posix(),
        "app": "dantzig",
        "request_id": f"dantzig:{extension}:{filename}",
    })
    if not result:
        return {"ok": False, "reason": "registration_pending", "project_uri": project["uri"]}
    file = result["file"]
    return {"ok": True, "uri": file.get("uri") or ATLAS_FILE + quote(file["id"], safe=""), "project_uri": project["uri"]}
