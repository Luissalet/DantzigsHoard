"""Native family deliveries for workshop plans."""
from hashlib import sha256
import json
from uuid import uuid4

from . import lots, service
from .hoard_link import family
from .models import FamilyRef, PartsDelivery, Problem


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
        key = str(uuid4())
        reference = {"uri": service.record_uri("problem", key), "revision": "1"}
        lot = {**envelope["payload"], "origin": envelope["origin"], "project": envelope["project"], "plan": reference,
               "scope": envelope["scope"], "flow_id": request.flow_id}
        data = {"name": "Lote · " + ", ".join(part["line_id"] for part in part_list),
                "source_uri": request.project.uri, "lot": lot, "unit": "min", "resources": ["Preparation"],
                "jobs": [{"id": part["line_id"], "material_line": part["line_id"], "durations": {}} for part in part_list]}
        try:
            draft = Problem.model_validate(data, context={"editable_lot": True}).model_dump()
        except ValueError:
            return failed(request.request_id, "invalid_parts")
        service.insert_record(db, "problem", draft, key=key)
        result = {"status": "done", "request_id": request.request_id, "result": reference,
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


def create_outbox(db):
    db.execute("""CREATE TABLE IF NOT EXISTS lot_outbox (
        plan_id TEXT NOT NULL, operation TEXT NOT NULL, request_id TEXT PRIMARY KEY,
        arguments TEXT NOT NULL, response TEXT
    )""")


def outgoing_for_plan(key: str) -> list[dict]:
    with service.connect() as db:
        create_outbox(db)
        rows = db.execute(
            "SELECT operation,arguments,response FROM lot_outbox WHERE plan_id=? ORDER BY rowid DESC", (key,)
        ).fetchall()
    return [{"operation": operation, "payload": json.loads(args)["payload"], "response": json.loads(result)}
            for operation, args, result in rows if result is not None]


def outgoing_lot(key: str):
    record = service.load(key)
    if record["kind"] != "problem" or not (record.get("lot") or {}).get("project"):
        raise KeyError(key)
    return record["lot"], {"uri": record["uri"], "revision": "1"}


def remote_result(app, tool, arguments):
    reply = family.call(app, tool, arguments, timeout=8.0)
    result = reply.get("result")
    if reply.get("ok") and isinstance(result, dict):
        return result
    return failed(arguments["request_id"], "destination_unavailable", retryable=True)


def send_lot(key, app, operation, lot, origin, payload):
    identity = canonical({"operation": operation, "origin": origin, "payload": payload})
    request_id = "dantzig:" + sha256(identity.encode("utf-8")).hexdigest()
    arguments = {"v": 1, "request_id": request_id, "flow_id": lot.get("flow_id") or key,
                 "origin": origin, "scope": lot["scope"],
                 "project": {k: v for k, v in lot["project"].items() if v is not None}, "payload": payload}
    with service.connect() as db:
        create_outbox(db)
        inserted = db.execute(
            "INSERT OR IGNORE INTO lot_outbox(plan_id,operation,request_id,arguments) VALUES(?,?,?,?)",
            (key, operation, request_id, canonical(arguments)),
        ).rowcount
        previous = db.execute("SELECT response FROM lot_outbox WHERE request_id=?", (request_id,)).fetchone()[0]
    if previous:
        stored = json.loads(previous)
        if stored.get("status") == "done":
            return stored

    recovered = None if inserted else remote_result(app, "family_delivery_get", {"request_id": request_id})
    if recovered and recovered.get("status") in {"done", "pending"}:
        answer = recovered
    else:
        answer = remote_result(app, operation, arguments)
    with service.connect() as db:
        db.execute("""UPDATE lot_outbox SET response=? WHERE request_id=?
                      AND (response IS NULL OR json_extract(response, '$.status') != 'done')""",
                   (canonical(answer), request_id))
        return json.loads(db.execute("SELECT response FROM lot_outbox WHERE request_id=?", (request_id,)).fetchone()[0])


def reserve(key: str, location: FamilyRef) -> dict:
    lot, origin = outgoing_lot(key)
    parts = [{**part, "part_ref": {k: v for k, v in part["part_ref"].items() if v is not None},
              "quantity": lots.demand(part["quantity"], lot["quantity"])} for part in lot["parts"]]
    return send_lot(key, "homehoard", "reserve_inventory", lot, origin,
                    {"plan": origin, "parts": parts, "location": location.model_dump(exclude_none=True)})


def track_purchases(key: str, currency: str, order_ref: str) -> dict:
    lot, origin = outgoing_lot(key)
    latest = next((entry["response"] for entry in outgoing_for_plan(key)
                   if entry["operation"] == "reserve_inventory" and entry["response"].get("status") == "done"), {})
    remaining = {line["line_id"]: line["missing"] for line in latest.get("details", {}).get("lines", [])}
    lines = []
    for part in lot["parts"]:
        quantity = remaining.get(part["line_id"], lots.demand(part["quantity"], lot["quantity"]))
        if quantity > 0:
            lines.append({"line_id": part["line_id"], "item": {k: v for k, v in part["part_ref"].items() if v is not None},
                          "quantity": quantity, "unit": part["unit"]})
    if not lines:
        return failed("", "no_missing_parts")
    return send_lot(key, "hermes", "track_purchase_lines", lot, origin,
                    {"lines": lines, "currency": currency, "order_ref": order_ref})
