"""Native family deliveries for workshop plans."""
from collections import defaultdict
from decimal import Decimal
from hashlib import sha256
import json
from urllib.parse import unquote
from uuid import uuid4

from . import lots, service
from .hoard_link import family
from .models import FamilyRef, PartsDelivery, Problem


LOT_DESTINATIONS = {"reserve_inventory": "homehoard", "track_purchase_lines": "hermes"}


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
        payload = envelope["payload"]
        name, part_list = payload.pop("name", "").strip(), payload["parts"]
        key = str(uuid4())
        reference = {"uri": service.record_uri("problem", key), "revision": "1"}
        lot = {**payload, "origin": envelope["origin"], "project": envelope["project"], "plan": reference,
               "scope": envelope["scope"], "flow_id": request.flow_id}
        data = {"name": f"{name} × {request.payload.quantity}" if name else "Lote · " + ", ".join(part["line_id"] for part in part_list),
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


def read_outgoing(db, key):
    rows = db.execute(
        "SELECT operation,request_id,arguments,response FROM lot_outbox WHERE plan_id=? ORDER BY rowid DESC", (key,)
    ).fetchall()
    return [{"operation": operation, "request_id": request_id, "payload": json.loads(args)["payload"],
             "response": json.loads(result) if result is not None else {"status": "pending", "request_id": request_id}}
            for operation, request_id, args, result in rows]


def confirmed_reservations(entries):
    seen = set()
    for entry in entries:
        response = entry["response"]
        if entry["operation"] != "reserve_inventory" or response.get("status") != "done":
            continue
        ref = response.get("result") or {}
        key = ref.get("uri") or entry["request_id"]
        if key in seen:
            continue
        seen.add(key)
        yield ref, response.get("details", {}).get("lines", [])


def reservation_quantities(entries, *, include_pending=False):
    totals = defaultdict(Decimal)
    for _, lines in confirmed_reservations(entries):
        for line in lines:
            totals[line["line_id"]] += Decimal(str(line["reserved"]))
    if include_pending:
        for entry in entries:
            answer = entry["response"]
            if entry["operation"] == "reserve_inventory" and answer.get("status") != "done" and (
                answer.get("status") == "pending" or answer.get("retryable")
            ):
                for part in entry["payload"]["parts"]:
                    totals[part["line_id"]] += Decimal(str(part["quantity"]))
    return totals


def outgoing_for_plan(key: str, summary: bool = False) -> list[dict] | dict:
    with service.connect() as db:
        create_outbox(db)
        entries = read_outgoing(db, key)
    if summary:
        return {"deliveries": entries, "reserved": {line: float(value) for line, value in reservation_quantities(entries).items()}}
    return entries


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


def queue_lot_request(db, key, operation, lot, origin, payload):
    identity = canonical({"operation": operation, "origin": origin, "payload": payload})
    request_id = "dantzig:" + sha256(identity.encode("utf-8")).hexdigest()
    arguments = {"v": 1, "request_id": request_id, "flow_id": lot.get("flow_id") or key,
                 "origin": origin, "scope": lot["scope"],
                 "project": {k: v for k, v in lot["project"].items() if v is not None}, "payload": payload}
    inserted = db.execute(
        "INSERT OR IGNORE INTO lot_outbox(plan_id,operation,request_id,arguments) VALUES(?,?,?,?)",
        (key, operation, request_id, canonical(arguments)),
    ).rowcount
    previous = db.execute("SELECT response FROM lot_outbox WHERE request_id=?", (request_id,)).fetchone()[0]
    return arguments, previous, not inserted


def send_lot(key, operation, lot, origin, payload):
    with service.connect() as db:
        create_outbox(db)
        arguments, previous, recover = queue_lot_request(db, key, operation, lot, origin, payload)
    return dispatch_lot(operation, arguments, previous, recover=recover)


def resume_lot(key: str, request_id: str) -> dict:
    with service.connect() as db:
        create_outbox(db)
        row = db.execute(
            "SELECT operation,arguments,response FROM lot_outbox WHERE plan_id=? AND request_id=?", (key, request_id)
        ).fetchone()
    if row is None:
        raise KeyError(request_id)
    operation, arguments, previous = row
    return dispatch_lot(operation, json.loads(arguments), previous, recover=True)


def dispatch_lot(operation, arguments, previous, *, recover):
    request_id = arguments["request_id"]
    app = LOT_DESTINATIONS[operation]
    if previous:
        stored = json.loads(previous)
        if stored.get("status") == "done":
            return stored

    recovered = remote_result(app, "family_delivery_get", {"request_id": request_id}) if recover else None
    if recovered and recovered.get("status") in {"done", "pending"}:
        answer = recovered
    else:
        answer = remote_result(app, operation, arguments)
    with service.connect() as db:
        db.execute("""UPDATE lot_outbox SET response=? WHERE request_id=?
                      AND (response IS NULL OR json_extract(response, '$.status') != 'done')""",
                   (canonical(answer), request_id))
        return json.loads(db.execute("SELECT response FROM lot_outbox WHERE request_id=?", (request_id,)).fetchone()[0])


def inventory_locations(query: str) -> dict:
    if not query.strip():
        return {"status": "empty", "locations": []}
    answer = family.call("homehoard", "home_list_location", {"location": query, "limit": 1}, timeout=8.0)
    result = answer.get("result") if answer.get("ok") else None
    if not isinstance(result, dict) or result.get("status") == "no_snapshot":
        return {"status": "unavailable", "locations": []}
    matches = [result["location"]] if result.get("location") else result.get("locations", [])
    choices = []
    for place in matches:
        uri = place.get("uri")
        revision = next((value for value in (place.get("revision"), place.get("updated_at"), result.get("exported_at"))
                         if value is not None), None)
        if uri and revision is not None:
            choices.append({"name": place["name"], "path": place["path"], "ref": {"uri": uri, "revision": str(revision)}})
    return {"status": "found" if choices else "not_found", "locations": choices}


def reservation_parts(lot, reserved=None):
    parts = []
    for part in lot["parts"]:
        needed = Decimal(str(lots.demand(part["quantity"], lot["quantity"]))) - (reserved or {}).get(part["line_id"], 0)
        if reserved is None or needed > 0:
            source = {key: value for key, value in part["part_ref"].items() if value is not None}
            parts.append({"line_id": part["line_id"], "part_ref": source, "quantity": float(needed), "unit": part["unit"]})
    return parts


def reserve(key: str, location: FamilyRef, only_missing: bool = False) -> dict:
    lot, origin = outgoing_lot(key)
    place = location.model_dump(exclude_none=True, exclude={"only_missing"})
    operation = "reserve_inventory"
    if not only_missing:
        return send_lot(key, operation, lot, origin,
                        {"plan": origin, "parts": reservation_parts(lot), "location": place})

    with service.connect() as db:
        create_outbox(db)
        db.execute("BEGIN IMMEDIATE")
        entries = read_outgoing(db, key)
        existing = next((entry for entry in entries if entry["operation"] == operation and
                         entry["payload"]["location"] == place), None)
        if not existing:
            parts = reservation_parts(lot, reservation_quantities(entries, include_pending=True))
            if not parts:
                if reservation_parts(lot, reservation_quantities(entries)):
                    return {"status": "pending", "request_id": "", "code": "reservation_in_progress"}
                return failed("", "no_missing_parts")
            arguments, previous, recover = queue_lot_request(
                db, key, operation, lot, origin, {"plan": origin, "parts": parts, "location": place})
    if existing:
        return resume_lot(key, existing["request_id"])
    return dispatch_lot(operation, arguments, previous, recover=recover)


def purchase_identity(entry):
    payload = entry["payload"]
    return payload["currency"].upper(), payload["order_ref"]


def track_purchases(key: str, currency: str, order_ref: str, only_uncovered: bool = False) -> dict:
    lot, origin = outgoing_lot(key)
    entries = outgoing_for_plan(key)
    if only_uncovered:
        previous = next((entry for entry in entries if entry["operation"] == "track_purchase_lines"
                         and purchase_identity(entry) == (currency.upper(), order_ref)), None)
        if previous:
            return resume_lot(key, previous["request_id"])
        coverage = purchase_progress(lot, origin, entries)["coverage"]
        remaining = {line["line_id"]: line["uncovered"] for line in coverage}
    else:
        reserved = reservation_quantities(entries)
        remaining = {part["line_id"]: float(Decimal(str(lots.demand(part["quantity"], lot["quantity"]))) -
                                           reserved.get(part["line_id"], 0)) for part in lot["parts"]}
    lines = []
    for part in lot["parts"]:
        quantity = remaining.get(part["line_id"], lots.demand(part["quantity"], lot["quantity"]))
        if quantity > 0:
            lines.append({"line_id": part["line_id"], "item": {k: v for k, v in part["part_ref"].items() if v is not None},
                          "quantity": quantity, "unit": part["unit"]})
    if not lines:
        return failed("", "no_uncovered_parts" if only_uncovered else "no_missing_parts")
    return send_lot(key, "track_purchase_lines", lot, origin,
                    {"lines": lines, "currency": currency, "order_ref": order_ref})


def purchase_receipts(key: str) -> dict:
    lot, origin = outgoing_lot(key)
    return purchase_progress(lot, origin, outgoing_for_plan(key))


def purchase_progress(lot, origin, entries):
    confirmed = [entry for entry in entries if entry["response"].get("status") == "done"]
    reserved = reservation_quantities(confirmed)
    sources = defaultdict(list)
    for ref, lines in confirmed_reservations(confirmed):
        for line in lines:
            if ref.get("uri") and line["reserved"] > 0:
                sources[line["line_id"]].append({"kind": "reservation", "ref": ref, "reserved": line["reserved"]})
    shipments, shipment_amounts = {}, {}
    confirmed_orders = set()
    prefix = "hoard://hermes/shipment/"
    for entry in confirmed:
        if entry["operation"] == "track_purchase_lines":
            confirmed_orders.add(purchase_identity(entry))
            ref = entry["response"].get("result") or {}
            uri = ref.get("uri", "")
            if uri.startswith(prefix):
                shipments.setdefault(uri, ref)
                amounts = shipment_amounts.setdefault(uri, {})
                for line in entry["payload"]["lines"]:
                    amounts.setdefault(line["line_id"], Decimal(str(line["quantity"])))
    parts = {part["line_id"]: part for part in lot["parts"]}
    received, pending, receipts_by_line, unread = {}, {}, {}, []
    for uri, ref in shipments.items():
        reply = family.call("hermes", "shipment_purchase_lines", {"shipment": unquote(uri[len(prefix):])}, timeout=8.0)
        result = reply.get("result") if reply.get("ok") else None
        order = result.get("order") if isinstance(result, dict) else None
        if not isinstance(order, dict) or order.get("origin", {}).get("uri") != origin["uri"]:
            unread.append(ref)
            continue
        matched = set()
        for line in order.get("lines", []):
            line_id = line.get("line_id")
            part = parts.get(line_id)
            if part is None or line.get("unit") != part["unit"]:
                continue
            item = line.get("item") or {}
            if any(item.get(field) != part["part_ref"].get(field) for field in ("uri", "revision", "locator")):
                continue
            matched.add(line_id)
            sources[line_id].append({"kind": "purchase", "ref": ref, "order_ref": order.get("order_ref"),
                                     "received": line["received"], "pending": line["pending"]})
            received[line_id] = received.get(line_id, Decimal(0)) + Decimal(str(line["received"]))
            pending[line_id] = pending.get(line_id, Decimal(0)) + Decimal(str(line["pending"]))
        for receipt in order.get("receipts", []):
            address = {"uri": uri, "locator": "receipt:" + receipt["id"]}
            quantities = {}
            for line in receipt["lines"]:
                line_id = line["line_id"]
                if line_id in matched:
                    quantities[line_id] = quantities.get(line_id, Decimal(0)) + Decimal(str(line["quantity"]))
            for line_id, quantity in quantities.items():
                receipts_by_line.setdefault(line_id, []).append({
                    "ref": address, "quantity": float(quantity), "received_at": receipt["received_at"],
                    "order_ref": order.get("order_ref"), "path": receipt.get("url"),
                })
    lines = [{"line_id": line_id, "unit": parts[line_id]["unit"], "received": float(quantity),
              "pending": float(pending[line_id]), "reserved": float(reserved.get(line_id, 0)),
              "available": float(Decimal(str(reserved.get(line_id, 0))) + quantity),
              "receipts": sorted(receipts_by_line.get(line_id, []), key=lambda receipt: receipt["received_at"], reverse=True)}
             for line_id, quantity in received.items()]
    unread_lines = sorted({line for ref in unread for line in shipment_amounts[ref["uri"]]})
    unconfirmed_orders = {}
    for entry in entries:
        answer = entry["response"]
        if entry["operation"] == "track_purchase_lines" and (answer.get("status") == "pending" or answer.get("retryable")):
            identity = purchase_identity(entry)
            if identity not in confirmed_orders:
                unconfirmed_orders.setdefault(identity, {line["line_id"]: Decimal(str(line["quantity"]))
                                                         for line in entry["payload"]["lines"]})
    unknown = [shipment_amounts[ref["uri"]] for ref in unread] + list(unconfirmed_orders.values())
    unconfirmed = {}
    for amounts in unknown:
        for line_id, quantity in amounts.items():
            unconfirmed[line_id] = unconfirmed.get(line_id, Decimal(0)) + quantity
    coverage = []
    for line_id, part in parts.items():
        required = lots.demand(part["quantity"], lot["quantity"])
        available = Decimal(str(reserved.get(line_id, 0))) + received.get(line_id, 0)
        incoming = pending.get(line_id, 0)
        checking = unconfirmed.get(line_id, 0)
        uncovered = max(0, Decimal(str(required)) - available - incoming - checking)
        coverage.append({"line_id": line_id, "unit": part["unit"], "required": required, "available": float(available),
                         "pending": float(incoming), "checking": float(checking), "uncovered": float(uncovered)})
    return {"lines": lines, "shipments": list(shipments.values()), "unread": unread, "unread_lines": unread_lines,
            "coverage": coverage, "sources": dict(sources)}
