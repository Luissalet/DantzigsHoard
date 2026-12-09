"""Native family deliveries for workshop plans."""
import json

from . import service
from .models import PartsDelivery, Problem


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def create_inbox(db):
    db.execute("""CREATE TABLE IF NOT EXISTS family_inbox (
        origin TEXT NOT NULL, request_id TEXT NOT NULL, arguments TEXT NOT NULL,
        response TEXT NOT NULL, PRIMARY KEY (origin, request_id)
    )""")


def failed(request_id, code, retryable=False):
    return {"status": "failed", "request_id": request_id, "code": code, "retryable": retryable}


def receive_parts(request: PartsDelivery) -> dict:
    envelope = request.model_dump(mode="json", exclude_none=True)
    identity = (request.origin.uri, request.request_id)
    encoded = canonical(envelope)
    with service.connect() as db:
        create_inbox(db)
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT arguments,response FROM family_inbox WHERE origin=? AND request_id=?", identity).fetchone()
        if row is not None:
            return json.loads(row[1]) if row[0] == encoded else failed(request.request_id, "request_mismatch")
        part_list = envelope["payload"]["parts"]
        lot = {**envelope["payload"], "origin": envelope["origin"], "project": envelope["project"],
               "scope": envelope["scope"], "flow_id": request.flow_id}
        data = {"name": "Lote · " + ", ".join(part["line_id"] for part in part_list),
                "source_uri": request.project.uri, "lot": lot, "unit": "min", "resources": ["Preparation"],
                "jobs": [{"id": part["line_id"], "material_line": part["line_id"], "durations": {}} for part in part_list]}
        try:
            draft = Problem.model_validate(data, context={"editable_lot": True}).model_dump()
        except ValueError:
            return failed(request.request_id, "invalid_parts")
        saved = service.insert_record(db, "problem", draft)
        result = {"status": "done", "request_id": request.request_id, "result": {"uri": saved["uri"], "revision": "1"},
                  "outputs": [], "details": {"quantity": request.payload.quantity, "parts": len(part_list),
                                             "requested_by": lot["requested_by"]}}
        db.execute("INSERT INTO family_inbox(origin,request_id,arguments,response) VALUES(?,?,?,?)",
                   (*identity, encoded, canonical(result)))
        return result


def delivery_get(request_id: str) -> dict:
    with service.connect() as db:
        create_inbox(db)
        rows = db.execute("SELECT response FROM family_inbox WHERE request_id=? LIMIT 2", (request_id,)).fetchall()
    if not rows:
        return {"status": "missing", "request_id": request_id}
    if len(rows) > 1:
        return failed(request_id, "ambiguous_request")
    return json.loads(rows[0][0])
