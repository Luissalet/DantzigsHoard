"""Convert an order sheet into the planner's normal problem format."""

import csv
import io
from itertools import count
import re
import unicodedata

from .models import Problem

TEMPLATE = "job,resource,duration,due,after\r\nA,Bench 1,15,30,\r\nA,Bench 2,12,,\r\nB,Bench 1,10,45,A\r\n"

ALIASES = {
    "pedido": "job", "recurso": "resource", "duracion": "duration", "entrega": "due",
    "disponible": "release", "limite": "deadline", "peso": "weight", "familia": "family",
    "despues": "after", "inicio": "start", "fin": "end", "unidad": "unit", "recurso_fijado": "fixed_resource", "inicio_fijado": "fixed_start",
}


def _header(value: str) -> str:
    word = "".join(c for c in unicodedata.normalize("NFKD", value) if not unicodedata.combining(c))
    key = "_".join(word.lower().split())
    return ALIASES.get(key, key)


def import_csv(text: str, name: str = "Pedidos") -> dict:
    text = text.lstrip("\ufeff\r\n")
    header = text.partition("\n")[0]
    try:
        dialect = csv.Sniffer().sniff(header, delimiters=",;\t")
    except csv.Error:
        raise ValueError("El CSV necesita encabezados de pedido, recurso y duraci\u00f3n.") from None
    reader = csv.DictReader(io.StringIO(text, newline=""), dialect=dialect)
    reader.fieldnames = [_header(field) for field in reader.fieldnames or []]
    fields = set(reader.fieldnames)
    if not {"job", "resource"} <= fields or not ("duration" in fields or {"start", "end"} <= fields):
        raise ValueError("El CSV necesita columnas job/resource/duration o pedido/recurso/duraci\u00f3n.")

    jobs, resources = {}, {}
    unit = ""
    for raw in reader:
        row = {key: value.strip() for key, value in raw.items() if key and isinstance(value, str)}
        if not any(row.values()):
            continue
        job_id, resource = row.get("job", ""), row.get("resource", "")
        if not job_id or not resource:
            raise ValueError(f"Fila {reader.line_num}: faltan el pedido o el recurso.")
        job = jobs.setdefault(job_id, {"id": job_id, "durations": {}})
        resources[resource] = None
        unit = unit or row.get("unit", "")
        try:
            duration = int(row["duration"]) if row.get("duration") else int(row.get("end", "")) - int(row.get("start", ""))
            job["durations"][resource] = duration
            for key in ("release", "due", "deadline", "weight", "fixed_start"):
                if row.get(key):
                    job[key] = int(row[key])
        except ValueError:
            raise ValueError(f"Fila {reader.line_num}: los tiempos y el peso deben ser enteros.") from None
        for key in ("family", "fixed_resource"):
            if row.get(key):
                job[key] = row[key]
        if row.get("after"):
            job["after"] = [part.strip() for part in re.split("[,|]", row["after"]) if part.strip()]

    return Problem(name=name or "Pedidos", unit=unit or "min", resources=list(resources), jobs=list(jobs.values())).model_dump()


def distinct_jobs(jobs: list[dict], occupied: set[str]) -> list[dict]:
    """Assign unused IDs and remap dependencies within the incoming group."""
    reserved = occupied | {job["id"] for job in jobs}
    renamed = {}
    for job in jobs:
        identifier = job["id"]
        if identifier in occupied:
            for index in count(2):
                new_id = f"{identifier} ({index})"
                if new_id not in reserved:
                    reserved.add(new_id)
                    renamed[identifier] = new_id
                    break
    return [
        {**job, "id": renamed.get(job["id"], job["id"]),
         "after": [renamed.get(parent, parent) for parent in job.get("after", [])]}
        for job in jobs
    ]


def duplicate_jobs(draft: dict, job_ids: list[str], offset: int = 0) -> dict:
    jobs = draft.get("jobs", [])
    selected = set(job_ids)
    copies = distinct_jobs([job for job in jobs if job["id"] in selected], {job["id"] for job in jobs})
    for copy in copies:
        for field in ("release", "due", "deadline", "fixed_start"):
            value = copy.get(field, 0 if field == "release" else None)
            if type(value) is int:
                copy[field] = value + offset
    return {"draft": {**draft, "jobs": [*jobs, *copies]}, "added": [job["id"] for job in copies]}
