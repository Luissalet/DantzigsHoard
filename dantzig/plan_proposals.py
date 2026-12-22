"""Changes an agent proposes to a saved plan, kept or discarded one by one."""
from __future__ import annotations

from copy import deepcopy

from . import service
from .hoard_link import fam_proposals
from .hoard_link.agentkit import AppError

FIELDS = {"family": "familia", "release": "disponible desde", "due": "entrega deseada", "deadline": "límite obligatorio", "weight": "peso del retraso",
          "fixed_resource": "recurso fijado", "fixed_start": "inicio fijado", "after": "después de", "material_lines": "materiales", "needs": "personas y útiles"}
PLAN = {"name": "Nombre del plan", "unit": "Unidad de tiempo", "family_change": "Cambio de familia", "horizon": "Horizonte", "objective": "Prioridad",
        "resources": "Recursos", "unavailability": "Cierres", "recurring_unavailability": "Cierres recurrentes", "calendar": "Horario", "shared": "Personas y útiles"}
OUTSIDE = ("lot", "source_uri", "additional_sources")


def load(_ctx, key):
    try:
        body = service.plan_body(key)
    except KeyError:
        return None
    return {name: value for name, value in body.items() if name not in OUTSIDE}


def apply(_ctx, ref, value):
    body = deepcopy(service.plan_body(ref.id))
    missing = value is fam_proposals.MISSING
    *path, last = ref.parts
    if ref.parts[0] == "jobs" and len(ref.parts) in (2, 3) and (len(ref.parts) == 2 or last == "@after"):
        rest = [job for job in body["jobs"] if job["id"] != ref.parts[1]]
        moved = value if len(ref.parts) == 2 else next(job for job in body["jobs"] if job["id"] == ref.parts[1])
        before = ref.after if len(ref.parts) == 2 else value
        if not missing or len(ref.parts) == 3:
            place = next((index + 1 for index, job in enumerate(rest) if job["id"] == before), 0 if before is None else len(rest))
            rest.insert(place, moved)
            if len(ref.parts) == 2:
                _wait_again(service.last_plan_with(ref.id, ref.parts[1]), rest, ref.parts[1])
        else:
            for job in rest:
                job["after"] = [parent for parent in job["after"] if parent != ref.parts[1]]
        body["jobs"] = rest
    else:
        node = body
        for part in path:
            node = next(item for item in node if item.get("id") == part) if isinstance(node, list) else node.setdefault(part, {})
        if missing:
            node.pop(last, None)
        else:
            node[last] = value
    try:
        service.update_problem(ref.id, body)
    except ValueError as error:
        errors = getattr(error, "errors", None)
        raise AppError("invalid", errors()[0]["msg"].removeprefix("Value error, ") if errors else str(error)) from None


def _wait_again(before, jobs, back):
    """A job that comes back after being taken out: the ones that waited for it wait for it again."""
    waited = {job["id"]: job["after"] for job in (before or {}).get("jobs", []) if back in job["after"]}
    for job in jobs:
        if job["id"] in waited and back not in job["after"]:
            job["after"] = [parent for parent in waited[job["id"]] if parent == back or parent in job["after"]] + [parent for parent in job["after"] if parent not in waited[job["id"]]]


def label(_doc, path):
    parts = fam_proposals.split_path(path)
    if parts[0] != "jobs":
        return PLAN.get(parts[0], parts[0]) + (f", {parts[1]}" if len(parts) > 1 else "")
    if len(parts) == 2:
        return parts[1]
    if parts[2] == "durations":
        return f"{parts[1]}, duración en {parts[3]}" if len(parts) > 3 else f"{parts[1]}, duraciones"
    return f"{parts[1]}, {'orden' if parts[2] == '@after' else FIELDS.get(parts[2], parts[2])}"


proposals = fam_proposals.Proposals(service.data_dir(), app="dantzig", ctx=lambda: None, sandbox=lambda _ctx: service.sandbox())
proposals.kind("plan", load=load, apply=apply, label=label, title=lambda _ctx, key: service.record_name(key, "problem"),
               url=lambda key, _path: f"/#/record/{key}")


def wire(call):
    proposals.tools(call=lambda _ctx, name, arguments: call(name, arguments), covers={"records", "plan_revisions"},
                    rehearse={"dantzig_edit_plan", "dantzig_record"})
