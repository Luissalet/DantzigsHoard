from fastapi import FastAPI, HTTPException

from fastapi.responses import FileResponse, Response
import json
from typing import Literal
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from pathlib import Path
from . import atlas, family_materials, family_related, fit, handoffs, knowledge, lots, orders, service, workshop
from .models import CompareRequest, DuplicateJobs, ExportRequest, FamilyRef, ImportOrders, InventoryReservation, LotComparison, LotDraft, LotRepeat, PartsDelivery, PreparationLot, Problem, PurchaseTracking, RecordReference, SharedWorkshop, SharedWorkshopPurchase, SharedWorkshopVariant, SolveRequest
from .solver import VerificationError
from .configurator.api import router as configurator_router
from .hoard_link.copilot import install_copilot
from .hoard_link import fam_gestures, fam_open, fam_proposals, family
from .plan_proposals import proposals
from .agent_bridge import router as agent_router

app = FastAPI(title="Dantzig's Hoard")
app.include_router(agent_router)   # /api/agent/tools and /api/agent/call: the Hub's proxy reaches the MCP tools

static = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=static), name="static")

app.include_router(configurator_router)
DATA_DIR = str(service.data_dir())
install_copilot(app, "dantzig", DATA_DIR, app_name="Dantzig's Hoard")
family.configure("dantzig", DATA_DIR)   # who asks the hub (the related panel relays through this app's token)
fam_open.install_fastapi(app)
family_related.install(app)
family_materials.install(app)
fam_proposals.install_fastapi(app, proposals)
fam_gestures.install_fastapi(app, root=Path(__file__).parent)


@app.get("/")
def home():
    return FileResponse(static / "index.html")


@app.get("/api/health")
def health():
    return {"service": "dantzig-hoard", "version": service.VERSION, "knowledge": knowledge.status()}


@app.get("/api/example")
def example():
    return service.example()


@app.get("/api/records")
def records(kind: str | None = None, query: str | None = None, received_lots: bool = False):
    return service.catalog(kind, query, received_lots=received_lots)


@app.get("/api/records/{key}")
def record(key: str):
    try:
        saved = service.load(key)
    except KeyError:
        raise HTTPException(404, "No se encuentra ese documento")
    knowledge.observe(saved["uri"])
    return saved


@app.get("/api/records/{key}/job-address")
def job_address(key: str, job: str):
    try:
        return service.job_address(key, job)
    except KeyError:
        raise HTTPException(404, "Este cálculo no tiene ese pedido")


@app.get("/api/records/{key}/references")
def record_references(key: str):
    try:
        return service.list_references(key)
    except KeyError:
        raise HTTPException(404, "No se encuentra ese documento")


@app.post("/api/records/{key}/references")
def save_reference(key: str, reference: RecordReference):
    try:
        return service.save_reference(key, reference.address, reference.title)
    except KeyError:
        raise HTTPException(404, "No se encuentra ese documento")


@app.delete("/api/records/{key}/references")
def remove_reference(key: str, address: str):
    try:
        return service.remove_reference(key, address)
    except KeyError:
        raise HTTPException(404, "No se encuentra ese documento")


@app.get("/api/orders/template.csv")
def orders_template():
    return Response("\ufeff" + orders.TEMPLATE, media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="orders.csv"'})


@app.post("/api/orders/import")
def import_orders(request: ImportOrders):
    try:
        return orders.import_csv(request.text, request.name)
    except ValueError as error:
        raise HTTPException(422, str(error))


@app.post("/api/family/plan_from_parts")
def plan_from_parts(request: PartsDelivery):
    return handoffs.receive_parts(request)


@app.get("/api/family/deliveries/{request_id}")
def family_delivery_get(request_id: str):
    return handoffs.delivery_get(request_id)


@app.get("/api/records/{key}/lot/draft")
@app.post("/api/records/{key}/lot/draft")
def lot_working_draft(key: str, request: LotDraft | None = None):
    try:
        return lots.working_draft(key, request)
    except KeyError:
        raise HTTPException(404, "Este plan no es el lote recibido")
    except ValueError as error:
        raise HTTPException(422, str(error))


@app.get("/api/records/{key}/lot/latest-comparison")
def latest_lot_comparison(key: str):
    try:
        return lots.latest_comparison(key)
    except KeyError:
        raise HTTPException(404, "Este plan no es el lote original")


@app.get("/api/records/{key}/lot/latest-shared-workshop")
def latest_shared_workshop(key: str):
    try:
        return workshop.latest_for_lot(key)
    except KeyError:
        raise HTTPException(404, "Este plan no es el lote original")


@app.get("/api/records/{key}/lot/shared-candidates")
def shared_workshop_candidates(key: str):
    return lots.preparation_choices(key)


@app.post("/api/records/{key}/lot/shared-workshop")
def shared_workshop(key: str, request: SharedWorkshop):
    try:
        return workshop.schedule(key, request)
    except KeyError:
        raise HTTPException(404, "No se encuentra uno de los lotes.")
    except ValueError as error:
        raise HTTPException(422, str(error))


@app.post("/api/records/{key}/lot/repeat")
def repeat_lot(key: str, request: LotRepeat):
    try:
        return lots.repeat_lot(key, request)
    except KeyError:
        raise HTTPException(404, "Este plan no es el lote original")


@app.get("/api/records/{key}/lot/handoffs")
def lot_handoffs(key: str, summary: bool = False):
    return handoffs.outgoing_for_plan(key, summary=summary)


@app.post("/api/records/{key}/lot/handoffs/{request_id}/resume")
def resume_lot_handoff(key: str, request_id: str):
    try:
        return handoffs.resume_lot(key, request_id)
    except KeyError:
        raise HTTPException(404, "Este plan no tiene esa entrega")


@app.get("/api/lots/inventory-locations")
def lot_inventory_locations(query: str = ""):
    return handoffs.inventory_locations(query)


@app.post("/api/records/{key}/lot/reserve")
def reserve_lot(key: str, location: InventoryReservation):
    try:
        return handoffs.reserve(key, location, only_missing=location.only_missing)
    except KeyError:
        raise HTTPException(404, "Este plan no tiene un lote con proyecto")


@app.post("/api/records/{key}/lot/purchases")
def track_lot_purchases(key: str, request: PurchaseTracking):
    try:
        return handoffs.track_purchases(key, request.currency, request.order_ref, request.only_uncovered)
    except KeyError:
        raise HTTPException(404, "Este plan no tiene un lote con proyecto")


@app.get("/api/records/{key}/lot/purchase-receipts")
def lot_purchase_receipts(key: str):
    try:
        return handoffs.purchase_receipts(key)
    except KeyError:
        raise HTTPException(404, "Este plan no tiene un lote con proyecto")


@app.post("/api/orders/duplicate")
def duplicate_jobs(request: DuplicateJobs):
    return orders.duplicate_jobs(request.draft, request.job_ids, request.offset)


@app.post("/api/problems")
def save(problem: Problem):
    return service.save_problem(problem.model_dump())


@app.put("/api/problems/{key}")
def update_problem(key: str, problem: Problem):
    try:
        return service.update_problem(key, problem.model_dump())
    except KeyError:
        raise HTTPException(404, "Este plan ya no está")


@app.get("/api/problems/{key}/revisions")
def plan_revisions(key: str):
    try:
        return service.plan_revisions(key)
    except KeyError:
        raise HTTPException(404, "Este plan ya no está")


@app.post("/api/problems/{key}/revisions/{n}/restore")
def restore_plan(key: str, n: int):
    try:
        return service.restore_plan(key, n)
    except KeyError:
        raise HTTPException(404, "Esa versión ya no está")


class FitTasks(BaseModel):
    tasks: list | dict | str
    name: str | None = None
    hours_per_day: float = 3
    start: str | None = None
    days: list[int] | None = None
    day_start: str = "09:00"
    source_uri: str | None = None


@app.post("/api/fit")
def fit_tasks(request: FitTasks):
    try:
        return fit.plan_tasks(**request.model_dump())
    except ValueError as error:
        raise HTTPException(422, str(error))


@app.post("/api/validate")
def validate(problem: Problem):
    return problem.model_dump()


@app.post("/api/exports")
def export(request: ExportRequest):
    return service.export_document(request.document, request.kind)


@app.get("/api/exports/{key}")
def download(key: str):
    try:
        record = service.load(key)
    except KeyError:
        raise HTTPException(404, "No se encuentra esa exportación")
    if record["kind"] != "export":
        raise HTTPException(404, "Ese documento no es una exportación")
    return Response(json.dumps(record["document"], ensure_ascii=False, indent=2),
                    media_type="application/json", headers={"Content-Disposition": f'attachment; filename="{record["name"]}"'})


@app.get("/api/atlas/projects")
def atlas_projects(query: str = ""):
    return atlas.projects(query)


@app.get("/api/atlas/projects/{project_id}/order-files")
def atlas_order_files(project_id: str, query: str = "", offset: int = 0,
                      file_format: Literal["csv", "json"] = "csv"):
    return atlas.order_files(project_id, query, offset, file_format)


@app.get("/api/atlas/projects/{project_id}/draft")
def atlas_project_draft(project_id: str):
    return atlas.project_draft(project_id)


@app.get("/api/atlas/files/{file_id}/draft")
def atlas_file_draft(file_id: str):
    try:
        return atlas.file_draft(file_id)
    except ValueError as error:
        raise HTTPException(422, str(error))


@app.post("/api/atlas/files/{file_id}/append")
def atlas_append_orders(file_id: str, draft: dict):
    try:
        return atlas.append_orders(file_id, draft)
    except ValueError as error:
        raise HTTPException(422, str(error))


@app.post("/api/records/{key}/project")
def atlas_publish_project(key: str):
    try:
        return atlas.publish_project(key)
    except KeyError:
        raise HTTPException(404, "Este documento no se encuentra")


@app.post("/api/records/{key}/shared-workshop/recalculate")
def shared_workshop_recalculate(key: str, seconds: float = 10):
    try:
        return workshop.recalculate(key, seconds)
    except KeyError:
        raise HTTPException(404, "Este cálculo no contiene una cola de taller disponible")
    except ValueError as error:
        raise HTTPException(422, str(error))


@app.post("/api/records/{key}/shared-workshop/variant")
def shared_workshop_variant(key: str, request: SharedWorkshopVariant):
    try:
        return workshop.simulate_closure(key, request)
    except KeyError:
        raise HTTPException(404, "Este cálculo no contiene una cola de taller")
    except ValueError as error:
        raise HTTPException(422, str(error))


@app.post("/api/records/{key}/shared-workshop/lots/{lot_id}/reserve")
def shared_workshop_reserve(key: str, lot_id: str, location: FamilyRef):
    try:
        return workshop.reserve_shortfall(key, lot_id, location)
    except KeyError:
        raise HTTPException(404, "Este cálculo no contiene ese lote con proyecto")


@app.post("/api/records/{key}/shared-workshop/lots/{lot_id}/purchases")
def shared_workshop_purchases(key: str, lot_id: str, request: SharedWorkshopPurchase):
    try:
        return workshop.track_shortfall(key, lot_id, request)
    except KeyError:
        raise HTTPException(404, "Este cálculo no contiene ese lote con proyecto")


@app.post("/api/records/{key}/shared-workshop/projects")
def atlas_publish_shared_projects(key: str):
    try:
        return atlas.publish_shared_projects(key)
    except KeyError:
        raise HTTPException(404, "Este cálculo no tiene lotes de origen")


@app.post("/api/records/{key}/shared-workshop/tables")
def atlas_publish_shared_tables(key: str):
    try:
        return atlas.publish_shared_tables(key)
    except KeyError:
        raise HTTPException(404, "Este cálculo conjunto no contiene una secuencia exportable")


@app.post("/api/records/{key}/shared-workshop/calendars")
def atlas_publish_shared_calendars(key: str):
    try:
        return atlas.publish_shared_calendars(key)
    except KeyError:
        raise HTTPException(404, "Este cálculo conjunto no tiene una agenda fechada")


@app.get("/api/records/{key}/shared-workshop/calendar.ics")
def shared_workshop_calendar(key: str):
    try:
        calendar = workshop.calendar_data(key)
    except KeyError:
        raise HTTPException(404, "Este cálculo conjunto no tiene una agenda fechada")
    return Response(calendar["calendar"], media_type="text/calendar",
                    headers={"Content-Disposition": f'attachment; filename="{calendar["filename"]}"'})


@app.post("/api/records/{key}/project/csv")
def atlas_publish_csv(key: str):
    try:
        return atlas.publish_csv(key)
    except KeyError:
        raise HTTPException(404, "Este documento no tiene una tabla exportable")


@app.post("/api/records/{key}/project/calendar")
def atlas_publish_variant_calendar(key: str):
    try:
        return atlas.publish_variant_calendar(key)
    except KeyError:
        raise HTTPException(404, "Esta comparación no tiene una variante con fechas")


@app.get("/api/records/{key}/calendar.ics")
def lot_variant_calendar(key: str):
    try:
        calendar = lots.variant_calendar(key)
    except KeyError:
        raise HTTPException(404, "Esta comparación no tiene una variante con fechas")
    return Response(calendar["calendar"], media_type="text/calendar",
                    headers={"Content-Disposition": f'attachment; filename="{calendar["filename"]}"'})


@app.post("/api/records/{key}/project/problem")
def atlas_publish_problem(key: str):
    try:
        return atlas.publish_problem(key)
    except KeyError:
        raise HTTPException(404, "Este documento no tiene un problema exportable")


@app.get("/api/knowledge/search")
def search_family(query: str, offset: int = 0):
    return knowledge.search_family(query, offset)


@app.get("/api/records/{key}/memory")
def memory_status(key: str):
    try:
        return knowledge.memory_status(key)
    except KeyError:
        raise HTTPException(404, "Este documento ya no está")


@app.post("/api/records/{key}/memory")
def publish_memory(key: str):
    try:
        return knowledge.publish(key)
    except KeyError:
        raise HTTPException(404, "Este documento no se puede publicar")


@app.get("/api/records/{key}/replan")
def replan_draft(key: str, cutoff: int):
    try:
        return service.replan_draft(key, cutoff)
    except KeyError:
        raise HTTPException(404, "Este documento no tiene una secuencia calculada")


@app.post("/api/records/{key}/deadline-variant")
def deadline_variant(key: str, name: str | None = None):
    try:
        return service.deadline_variant(key, name)
    except KeyError:
        raise HTTPException(404, "El cálculo no tiene límites obligatorios que flexibilizar")


@app.get("/api/records/{key}/preparation")
def configuration_draft(key: str, resource: str = "Preparation"):
    try:
        return service.configuration_draft(key, resource)
    except KeyError:
        raise HTTPException(404, "Este documento no tiene una lista de materiales")


@app.post("/api/records/{key}/preparation/lot")
def create_configuration_lot(key: str, request: PreparationLot):
    try:
        return atlas.create_configuration_lot(key, request)
    except KeyError:
        raise HTTPException(404, "Este documento no tiene una lista de materiales")
    except ValueError as error:
        raise HTTPException(422, str(error))


@app.get("/api/records/{key}/table.csv")
def table_download(key: str):
    try:
        table = service.record_csv(key)
    except KeyError:
        raise HTTPException(404, "Este documento no tiene una tabla exportable")
    return Response("﻿" + table["csv"], media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{table["filename"]}"'})


@app.post("/api/lots/readiness")
def lot_readiness(request: LotDraft):
    try:
        return lots.readiness(request)
    except ValueError as error:
        raise HTTPException(422, str(error))


@app.post("/api/lots/compare")
def compare_lot(request: LotComparison):
    try:
        return lots.compare(request)
    except ValueError as error:
        raise HTTPException(422, str(error))


@app.post("/api/comparisons")
def compare(request: CompareRequest):
    try:
        return service.compare_runs(**request.model_dump())
    except KeyError:
        raise HTTPException(404, "No se encuentra uno de los cálculos")


@app.post("/api/solve")
def solve(request: SolveRequest):
    try:
        return service.solve_problem(request.problem.model_dump(), request.seconds)
    except ValueError as error:
        raise HTTPException(422, str(error))
    except VerificationError as error:
        raise HTTPException(500, str(error))
