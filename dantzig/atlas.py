"""Exchange workshop references with the shared project app."""

from hashlib import sha256
from itertools import count
import json
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from urllib.parse import quote, unquote

from . import lots, orders, service, workshop
from .models import PreparationLot, Problem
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
            draft = Problem.model_validate_json(text, context={"editable_lot": True}).model_dump()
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
    new_jobs = orders.distinct_jobs(incoming["jobs"], {job["id"] for job in current_jobs})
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


def create_configuration_lot(record_id: str, settings: PreparationLot) -> dict:
    if not settings.project_id:
        return lots.create_configuration_lot(record_id, settings)
    remote = _call("atlas_project", {"project_id": settings.project_id})
    if not remote:
        raise ValueError("No se pudo abrir el proyecto de Atlas.")
    project = remote["project"]
    reference = {"uri": ATLAS_PROJECT + quote(project["id"], safe=""),
                 "revision": str(project.get("revision") or project["created"])}
    result = lots.create_configuration_lot(record_id, settings, project=reference,
                                           scope={"sphere": project["sphere"], "project": project["id"]})
    publish_project(result["id"])
    return result


def publish_project(record_id: str) -> dict:
    record = service.load(record_id)
    if record["kind"] not in {"problem", "run", "catalog", "config_run", "comparison"}:
        raise KeyError(record_id)
    source = record.get("source_uri") or (record.get("problem") or {}).get("source_uri") or ""
    if record.get("lot_review"):
        problem = service.load(record["base_id"])["problem"]
        project = (problem.get("lot") or {}).get("project") or {}
        source = project.get("uri") or problem.get("source_uri") or source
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


def publish_shared_projects(record_id: str) -> dict:
    record = service.load(record_id)
    shared = record.get("shared_workshop")
    if record["kind"] != "run" or not shared:
        raise KeyError(record_id)
    linked = []
    for uri, source_lots in shared_project_lots(shared).items():
        project_id = unquote(uri[len(ATLAS_PROJECT):])
        result = _call("atlas_family_reference_save", {
            "project_id": project_id, "uri": record["uri"], "title": record["name"],
        })
        title = " / ".join(lot["name"] for lot in source_lots)
        if result is not None:
            service.save_reference(record_id, uri, title)
        linked.append({"uri": uri, "title": title, "ok": result is not None})
    return {"projects": linked}


def shared_project_lots(review):
    projects = {}
    for lot in review["lots"]:
        uri = (lot.get("project") or {}).get("uri") or ""
        if uri.startswith(ATLAS_PROJECT):
            projects.setdefault(uri, []).append(lot)
    return projects


def publish_shared_calendars(record_id: str) -> dict:
    run = service.load(record_id)
    review = run.get("shared_workshop") or {}
    if not review.get("unit_seconds") or not run["result"]["schedule"]:
        raise KeyError(record_id)
    links = []
    for uri, source_lots in shared_project_lots(review).items():
        calendar = workshop.calendar_data(record_id, run, {lot["uri"] for lot in source_lots})
        file = _register_project_file(record_id, uri, "shared-workshop", "ics", calendar["calendar"].encode("utf-8"))
        links.append({**file, "project_uri": uri, "title": " / ".join(lot["name"] for lot in source_lots)})
    return {"projects": links}


def publish_shared_tables(record_id: str) -> dict:
    run = service.load(record_id)
    review = run.get("shared_workshop")
    if run["kind"] != "run" or not review or not run["result"]["schedule"]:
        raise KeyError(record_id)
    links = []
    for uri, source_lots in shared_project_lots(review).items():
        contents = workshop.project_schedule_csv(run, {lot["uri"] for lot in source_lots})
        file = _register_project_file(record_id, uri, "shared-sequence", "csv", contents.encode("utf-8-sig"))
        links.append({**file, "project_uri": uri, "title": " / ".join(lot["name"] for lot in source_lots)})
    return {"projects": links}


def publish_csv(record_id: str) -> dict:
    table = service.record_csv(record_id)
    return _publish_file(record_id, Path(table["filename"]).stem, "csv", table["csv"].encode("utf-8-sig"))


def publish_variant_calendar(record_id: str) -> dict:
    calendar = lots.variant_calendar(record_id)
    return _publish_file(record_id, Path(calendar["filename"]).stem, "ics", calendar["calendar"].encode("utf-8"))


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
    return _register_project_file(record_id, project["uri"], stem, extension, data)


def _register_project_file(record_id: str, project_uri: str, stem: str, extension: str, data: bytes) -> dict:
    project_id = unquote(project_uri[len(ATLAS_PROJECT):])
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
        return {"ok": False, "reason": "write_failed", "project_uri": project_uri}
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
        return {"ok": False, "reason": "registration_pending", "project_uri": project_uri}
    file = result["file"]
    return {"ok": True, "uri": file.get("uri") or ATLAS_FILE + quote(file["id"], safe=""), "project_uri": project_uri}
