"""Plans, calculations, catalogues and configurations as things the rest of the family can see, take and convert."""
from __future__ import annotations

from datetime import datetime, timedelta
from html import escape
import json

from . import lots, orders, service
from .hoard_link import fam_materials as fm
from .models import UNIT_SECONDS

KINDS = {kind: name for name, kind in service.ADDRESS_TYPES.items() if name != "export"}
STATES = {"optimal": "el mejor orden posible", "feasible": "orden válido", "infeasible": "no cabe", "unknown": "sin terminar"}
HUES = (75, 200, 25, 140, 300, 250)


def span(value, unit: str) -> str:
    """«635 minutos» as «10 h 35 min»; other units stay as they are."""
    if value is None:
        return ""
    seconds = UNIT_SECONDS.get(str(unit).strip().casefold())
    if seconds != 60 or value < 60:
        return f"{value} {'min' if seconds == 60 else unit}"
    days, rest = divmod(int(value), 1440)
    hours, minutes = divmod(rest, 60)
    return " ".join(part for part in (f"{days} d" if days else "", f"{hours} h" if hours else "", f"{minutes} min" if minutes else "") if part)


def summary(kind, body) -> str:
    if kind == "plan":
        return f"{len(body['jobs'])} pedidos en {len(body['resources'])} recursos"
    if kind == "run":
        if body.get("fit"):
            return body["fit"]["answer"]["text"]["es"]
        result = body["result"]
        done = f", acaba en {span(result['makespan'], result['unit'])}" if result.get("schedule") else ""
        late = len(((result.get("summary") or {}).get("late")) or [])
        return f"{len(body['problem']['jobs'])} pedidos, {STATES.get(result['status'], result['status'])}{done}" + (f", {late} con retraso" if late else "")
    if kind == "configuration":
        bom = body["result"].get("bom") or {}
        return f"{len(bom.get('lines', []))} componentes, {bom.get('total')} {bom.get('currency') or ''}".strip() if bom else STATES.get(body["result"].get("status"), "")
    if kind == "comparison":
        return f"{len(body.get('changes', []))} pedidos cambian"
    return f"{len(body.get('slots', []))} posiciones"


def formats(kind, body) -> list[str]:
    if kind == "run":
        dated = body.get("problem", {}).get("calendar") and body["result"].get("schedule")
        return (["table/csv"] if body["result"].get("schedule") else []) + (["deadline/ics"] if dated else []) + ["data/json"]
    if kind == "configuration":
        return (["table/csv"] if body["result"].get("bom") else []) + ["data/json"]
    if kind == "comparison":
        return (["table/csv"] if body.get("lot_review") else []) + ["data/json"]
    return ["table/csv", "data/json"] if kind == "plan" else ["data/json"]


def things(q):
    with service.connect() as db:
        db.execute(service.REVISIONS)
        sql = """SELECT r.id, r.kind, r.body, r.created, COALESCE(v.saved, r.created), COALESCE(v.n, 0) FROM records r
                 LEFT JOIN (SELECT record_id, MAX(n) AS n, MAX(saved) AS saved FROM plan_revisions GROUP BY record_id) v ON v.record_id = r.id"""
        if q.id:
            rows = db.execute(sql + " WHERE r.id = ?", (q.id,)).fetchall()
        else:
            wanted = [KINDS[kind] for kind in (q.kinds or KINDS) if kind in KINDS]
            sql += f" WHERE r.kind IN ({','.join('?' * len(wanted))})"
            rows = db.execute(sql + " ORDER BY COALESCE(v.saved, r.created) DESC LIMIT ?", (*wanted, 1000 if q.text else q.limit)).fetchall()
    found = []
    for key, stored, raw, created, updated, number in rows:
        kind = service.ADDRESS_TYPES.get(stored)
        if kind not in KINDS:
            continue
        body = json.loads(raw)
        name = body.get("name") or (body.get("catalog") or {}).get("name") or "Plan"
        found.append(fm.thing(kind, key, name, created=created, updated=updated, revision=f"{key[:8]}-{number}", summary=summary(kind, body),
                              formats=formats(kind, body)))
    return found


def gantt(run, width=1200) -> str:
    """The schedule as a drawing that reads on dark and on light."""
    result, problem = run["result"], run["problem"]
    rows = result["schedule"]
    resources = [name for name in problem["resources"] if any(row["resource"] == name for row in rows)]
    lane, left, top, total = 46, 190, 34, max(1, result["makespan"])
    scale = (width - left - 16) / total
    families = {name: HUES[index % len(HUES)] for index, name in enumerate(sorted({job.get("family") or "" for job in problem["jobs"]}))}
    family = {job["id"]: families[job.get("family") or ""] for job in problem["jobs"]}
    due = {job["id"]: job.get("due") for job in problem["jobs"]}
    height = top + lane * len(resources) + 10
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" width="{width}" height="{height}" font-family="Radio Canada,Segoe UI,sans-serif" font-size="15">',
           f'<rect width="{width}" height="{height}" fill="#262625"/>']
    for index in range(5):
        x = left + total * index / 4 * scale
        out.append(f'<path d="M{x:.1f} {top}V{height - 10}" stroke="#fff" stroke-opacity=".08"/><text x="{x:.1f}" y="22" fill="#acaba7" text-anchor="{"end" if index == 4 else "start"}">{escape(span(round(total * index / 4), result["unit"]))}</text>')
    for index, name in enumerate(resources):
        y = top + index * lane
        out.append(f'<path d="M0 {y + lane - .5}H{width}" stroke="#fff" stroke-opacity=".08"/><text x="14" y="{y + 28}" fill="#c2c1bd">{escape(name[:22])}</text>')
        for period in (result.get("closed_periods") or {}).get(name, []):
            end = min(period["end"], total)
            if period["start"] < end:
                out.append(f'<rect x="{left + period["start"] * scale:.1f}" y="{y}" width="{(end - period["start"]) * scale:.1f}" height="{lane - 1}" fill="#000" fill-opacity=".25"/>')
        for row in rows:
            if row["resource"] != name:
                continue
            size = max(2, (row["end"] - row["start"]) * scale - 2)
            late = due.get(row["job"]) is not None and row["end"] > due[row["job"]]
            label = escape(row["job"][:max(0, int(size / 8.2))])
            out.append(f'<rect x="{left + row["start"] * scale:.1f}" y="{y + 7}" width="{size:.1f}" height="{lane - 15}" rx="3" fill="oklch(.5 .06 {family[row["job"]]})"{" stroke=\"#e0705f\" stroke-width=\"2\"" if late else ""}/>'
                       f'<text x="{left + row["start"] * scale + 7:.1f}" y="{y + 28}" fill="#f2f1ee">{label}</text>')
    return "".join(out) + "</svg>"


def _drawing(run):
    folder = service.data_dir() / "previews"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{run['id']}.svg"
    if not path.is_file():
        path.write_text(gantt(run), encoding="utf-8")
    return path


def _facts(*rows):
    return fm.facts([{"label": {"es": es, "en": en}, "value": str(value)} for es, en, value in rows if value not in (None, "")])


def moment(problem, ticks) -> str:
    calendar, seconds = problem.get("calendar"), UNIT_SECONDS.get(str(problem["unit"]).strip().casefold())
    if not calendar or not seconds or ticks is None:
        return span(ticks, problem["unit"])
    return (datetime.fromisoformat(calendar["start"]) + timedelta(seconds=ticks * seconds)).strftime("%d/%m %H:%M")


def preview(ref):
    try:
        body = service.load(ref.id)
    except KeyError:
        return None
    if service.ADDRESS_TYPES.get(body["kind"]) != ref.kind:
        return None
    if ref.kind == "run":
        result, problem = body["result"], body["problem"]
        if not result["schedule"]:
            return [_facts(("Resultado", "Result", STATES.get(result["status"], result["status"])), ("Pedidos", "Jobs", len(problem["jobs"])))]
        rows = [[row["job"], row["resource"], moment(problem, row["start"]), moment(problem, row["end"])] for row in sorted(result["schedule"], key=lambda row: row["start"])]
        facts = body["fit"]["answer"]["facts"] if body.get("fit") else None
        said = [fm.text(body["fit"]["answer"]["text"]["es"])] if facts else []
        return [fm.image(_drawing(body), alt="Cronograma"), *said,
                fm.facts(facts) if facts else _facts(("Acaba en", "Finishes in", span(result["makespan"], result["unit"])), ("Con retraso", "Late", len(result["summary"]["late"])),
                                                     ("Resultado", "Result", STATES.get(result["status"], ""))),
                fm.table(["Pedido", "Recurso", "Inicio", "Fin"], rows[:50], total=len(rows))]
    if ref.kind == "plan":
        rows = [[job["id"], ", ".join(f"{name} {span(value, body['unit'])}" for name, value in job["durations"].items()), moment(body, job["due"]) if job.get("due") is not None else "",
                 ", ".join(job["after"])] for job in body["jobs"]]
        return [fm.table(["Pedido", "Dónde y cuánto", "Entrega", "Después de"], rows[:50], total=len(rows)), _facts(("Recursos", "Resources", ", ".join(body["resources"])))]
    if ref.kind == "configuration":
        bom = body["result"].get("bom")
        if not bom:
            return [_facts(("Resultado", "Result", STATES.get(body["result"].get("status"), "")))]
        return [fm.table(["Posición", "Componente", "Cantidad", "Total"], [[line["slot_label"], line["label"], line["qty"], str(line["total"])] for line in bom["lines"]][:50], total=len(bom["lines"])),
                _facts(("Total", "Total", f"{bom.get('total')} {bom.get('currency') or ''}"))]
    if ref.kind == "comparison":
        end = lambda side: f"{side['resource']}, {span(side['end'], side['unit'])}" if side else ""
        changes = body.get("changes", [])
        return [fm.table(["Pedido", "Antes", "Después"], [[row["job"], end(row["base"]), end(row["variant"])] for row in changes][:50], total=len(changes))]
    slots = body.get("slots", [])
    return [fm.table(["Posición", "Opciones"], [[slot.get("label") or slot["id"], ", ".join(option.get("label") or option["id"] for option in slot.get("options", []))[:200]] for slot in slots][:50], total=len(slots))]


def material(ref, type):
    try:
        body = service.load(ref.id)
    except KeyError:
        return None
    if type == "data/json":
        return fm.data({name: value for name, value in body.items() if name != "id"}, title=body.get("name"))
    if type == "table/csv":
        return fm.content(orders.export_csv(body) if ref.kind == "plan" else service.record_csv(ref.id)["csv"], type)
    if type == "deadline/ics":
        calendar = body["problem"]["calendar"]
        return fm.content(lots.calendar_text(ref.id, body, datetime.fromisoformat(calendar["start"]), UNIT_SECONDS[body["problem"]["unit"].strip().casefold()]), type)
    return None


def install(app):
    fm.install_fastapi(app, "dantzig", things=things, preview=preview, material=material)
