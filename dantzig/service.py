"""Shared native application service used by both HTTP and MCP."""
from pathlib import Path
import csv
import io
import json
import os
import sqlite3
import unicodedata
import uuid
from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from urllib.parse import quote
from .models import Problem, SolveRequest, ExportRequest
from .solver import schedule_summary, solve
from .schedule_impacts import schedule_impacts


VERSION = "0.1.0"

ADDRESS_TYPES = {"problem": "plan", "run": "run", "catalog": "catalog",
                 "config_run": "configuration", "comparison": "comparison", "export": "export"}


def record_uri(kind, key):
    uri_type = ADDRESS_TYPES.get(kind)
    return f"hoard://dantzig/{uri_type}/{quote(key, safe='')}" if uri_type else None


def data_dir():
    return Path(os.environ.get("DANTZIG_DATA", Path(__file__).resolve().parents[1] / "data"))


_shared = ContextVar("dantzig_shared_connection", default=None)


@contextmanager
def connect(timeout=30):
    shared = _shared.get()
    if shared is not None:
        yield shared
        return
    root = data_dir()
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / "dantzig.db", timeout=timeout)
    try:
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS records (id TEXT PRIMARY KEY, kind TEXT NOT NULL, body TEXT NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP)")
            yield db
    finally:
        db.close()


@contextmanager
def sandbox():
    """One transaction that every call to :func:`connect` joins; an exception undoes all of it."""
    with connect() as ready:
        ready.execute("SELECT 1 FROM records LIMIT 1")
    db = sqlite3.connect(data_dir() / "dantzig.db", timeout=30, check_same_thread=False, isolation_level=None)
    token = None
    try:
        db.execute("BEGIN IMMEDIATE")
        token = _shared.set(db)
        yield db
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        raise
    finally:
        if token is not None:
            _shared.reset(token)
        db.close()


def insert_record(db, kind, body, *, key=None):
    key = key or str(uuid.uuid4())
    db.execute("INSERT INTO records(id,kind,body) VALUES(?,?,?)", (key, kind, json.dumps(body, ensure_ascii=False)))
    return {**body, "id": key, "uri": record_uri(kind, key)}


def save(kind, body):
    with connect() as db:
        return insert_record(db, kind, body)


def load(key):
    with connect() as db:
        row = db.execute("SELECT kind,body FROM records WHERE id=?", (key,)).fetchone()
    if not row:
        raise KeyError(key)
    kind, raw = row
    record = json.loads(raw)
    if kind == "run":
        result = record["result"]
        if result.get("schedule") and "summary" not in result:
            result["summary"] = schedule_summary(Problem.model_validate(record["problem"]),
                                                 result["schedule"], result["makespan"])
    return {**record, "id": key, "kind": kind, "uri": record_uri(kind, key)}


@contextmanager
def reference_store(key):
    with connect() as db:
        if not db.execute("SELECT 1 FROM records WHERE id=?", (key,)).fetchone():
            raise KeyError(key)
        db.execute(
            """CREATE TABLE IF NOT EXISTS record_references (
                record_id TEXT NOT NULL, address TEXT NOT NULL, title TEXT NOT NULL,
                PRIMARY KEY (record_id, address)
            )"""
        )
        yield db


def list_references(key):
    with reference_store(key) as db:
        return [
            {"address": address, "title": title}
            for address, title in db.execute(
                "SELECT address, title FROM record_references WHERE record_id=? ORDER BY rowid", (key,)
            )
        ]


def save_reference(key, address, title=""):
    title = title or address
    with reference_store(key) as db:
        db.execute(
            """INSERT INTO record_references(record_id, address, title) VALUES(?,?,?)
               ON CONFLICT(record_id, address) DO UPDATE SET title=excluded.title""",
            (key, address, title),
        )
    return {"address": address, "title": title}


def remove_reference(key, address):
    with reference_store(key) as db:
        cursor = db.execute("DELETE FROM record_references WHERE record_id=? AND address=?", (key, address))
        return {"removed": cursor.rowcount > 0}


def job_address(key: str, job: str) -> dict:
    run = load(key)
    if run["kind"] != "run" or not any(item["id"] == job for item in run["problem"]["jobs"]):
        raise KeyError(key)
    return {"job": job, "uri": run["uri"] + "#" + quote("job:" + job, safe="")}


def record_name(key, kind):
    """Read the display name for a related-items question, without decoding the document."""
    with connect(timeout=0.5) as db:
        row = db.execute(
            """SELECT json_extract(body, CASE kind WHEN 'config_run' THEN '$.catalog.name' ELSE '$.name' END)
               FROM records WHERE id=? AND kind=?""",
            (key, kind),
        ).fetchone()
    if row is None:
        raise KeyError(key)
    return row[0]


def _search_text(text):
    return "".join(char for char in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(char))


def catalog(kind=None, query=None, received_lots=False):
    sql = """SELECT id,kind,json_extract(body,'$.name'),created,
                    json_extract(body,'$.lot.plan.uri'),json_extract(body,'$.lot.requested_by')
             FROM records"""
    params = ()
    if kind:
        sql += " WHERE kind=?"
        params = (kind,)
    sql += " ORDER BY rowid DESC"
    terms = _search_text(query or "").split()
    with connect() as db:
        records = []
        for key, record_kind, name, created, lot_uri, requested_by in db.execute(sql, params):
            uri = record_uri(record_kind, key)
            received_lot = record_kind == "problem" and lot_uri == uri
            if received_lots and not received_lot:
                continue
            record = {"id": key, "kind": record_kind, "name": name or "Plan", "created": created, "uri": uri}
            if received_lot:
                record.update(received_lot=True, requested_by=requested_by)
            records.append(record)
    if not terms:
        return records
    return [record for record in records if all(term in _search_text(record["name"]) for term in terms)]


def save_problem(problem: dict):
    return save("problem", Problem.model_validate(problem).model_dump())


REVISIONS = """CREATE TABLE IF NOT EXISTS plan_revisions (
    record_id TEXT NOT NULL, n INTEGER NOT NULL, body TEXT NOT NULL, saved TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (record_id, n)
)"""


def plan_body(key: str) -> dict:
    """The saved problem itself, without the fields that identify the record."""
    record = load(key)
    if record["kind"] != "problem":
        raise KeyError(key)
    return {name: value for name, value in record.items() if name not in ("id", "kind", "uri")}


@contextmanager
def alone():
    """Read a plan and write it with nobody writing in between; inside another transaction it is that one."""
    if _shared.get() is not None:
        yield _shared.get()
    else:
        with sandbox() as db:
            yield db


def update_problem(key: str, problem: dict) -> dict:
    """Change a saved plan in place. The earlier version stays in ``plan_revisions``; runs keep their own input."""
    clean = Problem.model_validate(problem, context={"editable_lot": True}).model_dump()
    with alone() as db:
        before = plan_body(key)
        if clean != Problem.model_validate(before, context={"editable_lot": True}).model_dump():
            db.execute(REVISIONS)
            number = db.execute("SELECT COALESCE(MAX(n), 0) + 1 FROM plan_revisions WHERE record_id=?", (key,)).fetchone()[0]
            db.execute("INSERT INTO plan_revisions(record_id, n, body) VALUES(?,?,?)", (key, number, json.dumps(before, ensure_ascii=False)))
            db.execute("UPDATE records SET body=? WHERE id=?", (json.dumps(clean, ensure_ascii=False), key))
    return {**clean, "id": key, "uri": record_uri("problem", key)}


def edit_plan(key: str, changes: dict | None = None, jobs: list[dict] | None = None, remove_jobs: list[str] | None = None) -> dict:
    """Apply fields of the plan, jobs by id (new ids are added) and removals to a saved plan. Several at once all stay."""
    with alone():
        draft = plan_body(key)
        draft.update({name: value for name, value in (changes or {}).items() if name != "jobs"})
        gone = set(remove_jobs or [])
        current = {job["id"]: dict(job) for job in draft["jobs"] if job["id"] not in gone}
        for job in current.values():
            job["after"] = [parent for parent in job.get("after", []) if parent not in gone]
        for job in jobs or []:
            if not job.get("id"):
                raise ValueError("Cada pedido necesita su identificador en «id».")
            current[job["id"]] = {**current.get(job["id"], {}), **job}
        return update_problem(key, {**draft, "jobs": list(current.values())})


def plan_revisions(key: str) -> list[dict]:
    plan_body(key)
    with connect() as db:
        db.execute(REVISIONS)
        rows = db.execute("SELECT n, saved, json_array_length(body, '$.jobs') FROM plan_revisions WHERE record_id=? ORDER BY n DESC", (key,)).fetchall()
    return [{"n": n, "saved": saved, "jobs": jobs} for n, saved, jobs in rows]


def last_plan_with(key: str, job_id: str) -> dict | None:
    """The newest earlier version of a plan that had this job."""
    with connect() as db:
        db.execute(REVISIONS)
        for (body,) in db.execute("SELECT body FROM plan_revisions WHERE record_id=? ORDER BY n DESC", (key,)):
            plan = json.loads(body)
            if any(job["id"] == job_id for job in plan["jobs"]):
                return plan
    return None


def restore_plan(key: str, n: int) -> dict:
    with connect() as db:
        db.execute(REVISIONS)
        row = db.execute("SELECT body FROM plan_revisions WHERE record_id=? AND n=?", (key, n)).fetchone()
    if row is None:
        raise KeyError(key)
    return update_problem(key, json.loads(row[0]))


def solve_plan(key: str, seconds: float = 10) -> dict:
    """Calculate a saved plan as it is now; the run remembers which plan it came from."""
    return save("run", {**run_problem(plan_body(key), seconds), "plan_uri": record_uri("problem", key)})


def export_document(document: dict | list[dict], kind: str = "problem"):
    request = ExportRequest(document=document, kind=kind)
    filename = "dantzig-problema.json" if request.kind == "problem" else "dantzig-resultados.json"
    record = save("export", {"name": filename, "document": request.document})
    return {"id": record["id"], "url": f"/api/exports/{record['id']}", "filename": filename, "uri": record["uri"]}


def run_problem(problem: dict, seconds: float) -> dict:
    request = SolveRequest(problem=problem, seconds=seconds)
    return {"name": request.problem.name, "problem": request.problem.model_dump(),
            "result": solve(request.problem, request.seconds)}


def solve_problem(problem: dict, seconds: float = 10):
    return save("run", run_problem(problem, seconds))


def deadline_variant(key: str, name: str | None = None) -> dict:
    original = load(key)
    if original["kind"] != "run" or original["result"]["status"] != "infeasible":
        raise KeyError(key)

    draft = original["problem"]
    deadlines = {}
    for job in draft["jobs"]:
        if job.get("deadline") is not None:
            deadlines[job["id"]] = job["deadline"]
            job.update(due=job["deadline"], deadline=None)
    if not deadlines:
        raise KeyError(key)

    draft["name"] = name or f"{original['name']} \u00b7 Plazos flexibles"
    draft["objective"] = "tardiness_then_makespan"
    variant = run_problem(draft, 10)
    exceeded = [
        {"job": row["job"], "deadline": deadlines[row["job"]], "end": row["end"],
         "delay": row["end"] - deadlines[row["job"]]}
        for row in variant["result"]["schedule"]
        if row["job"] in deadlines and row["end"] > deadlines[row["job"]]
    ]
    variant["deadline_review"] = {"original_uri": original["uri"], "exceeded": exceeded}
    return save("run", variant)


def replan_draft(key: str, cutoff: int) -> dict:
    """Keep the original assignments of started jobs and delay the remaining work."""
    run = load(key)
    if run["kind"] != "run" or not run["result"]["schedule"]:
        raise KeyError(key)
    draft, fixed = replan_problem(run, cutoff)
    return {"draft": draft, "base_id": key, "fixed_jobs": fixed}


def replan_problem(run: dict, cutoff: int) -> tuple[dict, int]:
    draft = run["problem"]
    rows = {row["job"]: row for row in run["result"]["schedule"]}
    fixed = 0
    for job in draft["jobs"]:
        row = rows[job["id"]]
        if row["start"] < cutoff:
            job.update(fixed_resource=row["resource"], fixed_start=row["start"])
            fixed += 1
        else:
            job["release"] = max(job.get("release", 0), cutoff)
    return draft, fixed


def configuration_draft(key: str, resource: str = "Preparation", *, saved_lot: bool = False) -> dict:
    """Prepare an editable job per material line, with no estimated durations."""
    record = load(key)
    bom = record["result"].get("bom") if record["kind"] == "config_run" else None
    if not bom or not bom["lines"]:
        raise KeyError(key)
    quantity = record["catalog"].get("batch_size", 1) if saved_lot else 1
    reference = {"uri": record["uri"], "revision": "1"}
    jobs, parts = [], []
    for number, line in enumerate(bom["lines"], 1):
        title = f"{number} \u00b7 {line['label']}"
        if not saved_lot:
            title += f" \u00d7 {line['qty']}"
        jobs.append({"material_line": line["slot"], "id": title, "durations": {},
                     "family": "", "release": 0, "weight": 1, "after": []})
        part_ref = {**reference, "uri": f"{record['uri']}/part/{number}"} if saved_lot else reference
        per_unit = line["qty"] / quantity if saved_lot else line["qty"]
        parts.append({"line_id": line["slot"], "part_ref": part_ref, "quantity": per_unit, "unit": "unit"})
    lot = {"quantity": quantity, "origin": reference, "parts": parts}
    return {"name": record["catalog"]["name"], "source_uri": record["uri"], "unit": "min", "lot": lot,
            "resources": [resource], "jobs": jobs, "unavailability": {}, "family_change": 0, "horizon": None,
            "objective": "tardiness_then_makespan"}


def lot_comparison_rows(record):
    review = record["lot_review"]
    base, variant = load(record["base_id"]), load(record["variant_id"])
    before, after = ({row["job"]: row for row in run["result"]["schedule"]} for run in (base, variant))
    deferred = {row["job"]: row["waiting_for"] for row in review.get("deferred", [])}
    parts_by_job = defaultdict(list)
    linked_lines = set()
    for part in review["affected"]:
        parts_by_job[part["job"]].append(part)
        linked_lines.add(part["line_id"])

    def part_columns(part):
        reference = part["part_ref"]
        return {"material_line": part["line_id"], "required": part["required"], "available": part["available"],
                "missing": part["missing"], "material_unit": part["unit"],
                "arrival": None if review.get("only_available") else part.get("available_at", review["available_at"]),
                "part_uri": reference["uri"], "part_locator": reference.get("locator"),
                "part_revision": reference["revision"]}

    for job in base["problem"]["jobs"]:
        name = job["id"]
        entry = {"job": name, "time_unit": review["unit"], "waiting_for": ", ".join(deferred.get(name, [])),
                 "variant_status": "deferred" if name in deferred else "scheduled" if name in after else "unscheduled"}
        for label, run, assignments in [("base", base, before), ("variant", variant, after)]:
            if name in assignments:
                row = assignments[name]
                entry.update({f"{label}_{field}": row[field] for field in ("resource", "start", "end")})
                entry[label + "_job_uri"] = run["uri"] + "#" + quote("job:" + name, safe="")
        for part in parts_by_job.get(name) or [None]:
            yield {**entry, **part_columns(part)} if part else entry
    for part in review["shortages"]:
        if part["line_id"] not in linked_lines:
            yield {"time_unit": review["unit"], **part_columns(part)}


def record_csv(key: str):
    """Export a saved schedule, bill of materials or lot scenario with stable column names."""
    record = load(key)
    result = record.get("result") or {}
    if record["kind"] == "run":
        filename = "schedule.csv"
        columns = ["job", "resource", "start", "end", "unit", "tardiness"]
        due = {job["id"]: job.get("due") for job in record["problem"]["jobs"]}
        rows = []
        for row in sorted(result["schedule"], key=lambda row: (row["resource"], row["start"])):
            target = due[row["job"]]
            rows.append({**row, "unit": record["problem"]["unit"],
                         "tardiness": None if target is None else max(0, row["end"] - target)})
    elif record["kind"] == "config_run" and result.get("bom") is not None:
        filename = "materials.csv"
        columns = ["slot_label", "label", "qty", "unit_price", "total", "currency"]
        bom = result["bom"]
        rows = [{**line, "currency": bom["currency"]} for line in bom["lines"]]
    elif record["kind"] == "comparison" and record.get("lot_review"):
        filename = "lot-scenarios.csv"
        columns = ["job", "time_unit", "base_resource", "base_start", "base_end", "base_job_uri",
                   "variant_status", "variant_resource", "variant_start", "variant_end", "variant_job_uri",
                   "waiting_for", "material_line", "material_unit", "required", "available", "missing", "arrival",
                   "part_uri", "part_locator", "part_revision"]
        rows = lot_comparison_rows(record)
    else:
        raise KeyError(key)
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return {"filename": filename, "csv": buffer.getvalue(), "url": f"/api/records/{key}/table.csv"}


def compare_runs(base_id: str, variant_id: str, name: str | None = None, *, lot_review: dict | None = None):
    """Persist the differences between two immutable calculations."""
    base, variant = load(base_id), load(variant_id)
    for run in (base, variant):
        if run["kind"] != "run":
            raise KeyError(run["id"])

    def rows(run):
        due = {job["id"]: job.get("due") for job in run["problem"]["jobs"]}
        return {
            row["job"]: {
                **row, "unit": run["problem"]["unit"],
                "tardiness": None if due[row["job"]] is None else max(0, row["end"] - due[row["job"]]),
            }
            for row in run["result"]["schedule"]
        }

    before, after = rows(base), rows(variant)
    changes = [
        {"job": job, "base": before.get(job), "variant": after.get(job)}
        for job in dict.fromkeys([*before, *after])
        if before.get(job) != after.get(job)
    ]
    title = name or f"{base['name']} → {variant['name']}"
    body = {"name": title, "base_id": base_id, "variant_id": variant_id, "changes": changes,
            "schedule_impacts": schedule_impacts(base, variant)}
    if lot_review is not None:
        body["lot_review"] = lot_review
    return save("comparison", body)


def example():
    raw = [("A",6,8,12,"a"),("B",4,7,7,"b"),("C",9,5,11,"a"),("D",5,4,9,"b"),("E",3,6,18,"a"),("F",7,3,14,"b")]
    return Problem(name="Taller · seis pedidos de ejemplo", resources=["Máquina 1", "Máquina 2"], family_change=3,
                   jobs=[dict(id=k,durations={"Máquina 1":a,"Máquina 2":b},due=d,family=f) for k,a,b,d,f in raw]).model_dump()
