"""Static discovery; neither import nor tools/list opens the database."""
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp_types import ToolAnnotations
from pydantic import NaiveDatetime
from . import atlas, fit, handoffs, knowledge, lots, orders, service, workshop
from .hoard_link import family
from .models import (
    FamilyRef, LotComparison, LotDraft, LotRepeat, Nonnegative, PartsDelivery, PartsPayload,
    PreparationLot, ScenarioClosure, SharedWorkshop, SharedWorkshopPurchase, SharedWorkshopVariant,
)
from .configurator.mcp_tools import register as register_configurator

mcp = MCPServer("Dantzig's Hoard")
family.configure("dantzig", str(service.data_dir()))


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_validate(problem: dict) -> dict:
    """Validate and normalize a scheduling problem, including one-off and recurring resource closures, without saving or solving it."""
    return service.Problem.model_validate(problem).model_dump()


@mcp.tool()
def dantzig_export(document: dict | list[dict], kind: str = "problem") -> dict:
    """Preserve an exact JSON document and return its relative HTTP download URL. Does not start HTTP. kind is problem or results."""
    return service.export_document(document, kind)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_health() -> dict:
    """Report that the planner answers, with its version. Opens no record and solves nothing."""
    return {"ok": True, "service": "dantzig-hoard", "version": service.VERSION}


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_example() -> dict:
    """Get an invented six-job problem and all explicit model fields."""
    return service.example()


@mcp.tool()
def dantzig_save_problem(problem: dict) -> dict:
    """Validate and save an immutable scheduling problem. Times are integral."""
    return service.save_problem(problem)


@mcp.tool()
def dantzig_solve(problem: dict, seconds: float = 10) -> dict:
    """Schedule alternative resources, release dates, deadlines, precedence, family changes and one-off and recurring resource closures. Unavailable periods are half-open, jobs cannot cross them. Returns optimal/feasible/infeasible/unknown and persists the exact input with its result."""
    return service.solve_problem(problem, seconds)


@mcp.tool()
def dantzig_edit_plan(plan_id: str, changes: dict | None = None, jobs: list[dict] | None = None, remove_jobs: list[str] | None = None) -> dict:
    """Change a saved plan in place: changes = fields of the plan (name, resources, unavailability, objective…); jobs = [{id, durations, due, after, …}] with only the fields that change, new ids are added; remove_jobs = ids. The earlier version is kept (dantzig_plan_revisions). In a proposal, each field is a change the person keeps or discards."""
    return service.edit_plan(plan_id, changes, jobs, remove_jobs)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_plan_revisions(plan_id: str) -> list[dict]:
    """Earlier versions of a saved plan, newest first."""
    return service.plan_revisions(plan_id)


@mcp.tool()
def dantzig_restore_plan(plan_id: str, n: int) -> dict:
    """Go back to an earlier version of a plan (n from dantzig_plan_revisions). The one there is now is kept too."""
    return service.restore_plan(plan_id, n)


@mcp.tool()
def dantzig_solve_plan(plan_id: str, seconds: float = 10) -> dict:
    """Calculate a saved plan as it is now and save the run."""
    return service.solve_plan(plan_id, seconds)


@mcp.tool()
def dantzig_plan_from_table(text: str, name: str = "Pedidos") -> dict:
    """Save a plan from a CSV table. With job/resource/duration columns it is a workshop plan; with a task name and hours, minutes or a due date, a list of tasks for one person."""
    return service.save_problem(orders.import_table(text, name))


@mcp.tool()
def dantzig_fit_tasks(tasks: list | dict | str, name: str | None = None, hours_per_day: float = 3, start: str | None = None,
                      days: list[int] | None = None, day_start: str = "09:00", source_uri: str | None = None) -> dict:
    """Say whether some tasks can be done before their dates, and in which order (¿llego a tiempo?). tasks: [{title, hours or minutes, due (ISO date), after, who}] or a text list ("- Informe (3 h) para 24/12"). hours_per_day: the time there is each day; days: 0 is Monday. Saves the dated plan and answers yes or no in one sentence, with what is late and by how much."""
    return fit.plan_tasks(tasks, name, hours_per_day, start, days, day_start, source_uri)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_import_orders(text: str, name: str = "Pedidos") -> dict:
    """Preview a planning problem from CSV rows with job/resource/duration and optional constraints."""
    return orders.import_csv(text, name)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_duplicate_jobs(draft: dict, job_ids: list[str], offset: Nonnegative = 0) -> dict:
    """Copy a group of jobs in a draft with new IDs, remap their dependencies, and shift the copies' time fields."""
    return orders.duplicate_jobs(draft, job_ids, offset)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_replan_draft(record_id: str, cutoff: int) -> dict:
    """Freeze jobs started before the cutoff and prepare the rest for rescheduling."""
    return service.replan_draft(record_id, cutoff)


@mcp.tool()
def dantzig_deadline_variant(record_id: str, name: str | None = None) -> dict:
    """Save a variant of an infeasible run with hard deadlines treated as due dates. Reports exceeded deadlines."""
    return service.deadline_variant(record_id, name)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_configuration_draft(record_id: str, resource: str = "Preparation") -> dict:
    """Create an editable planning draft from a saved bill of materials, without estimated times."""
    return service.configuration_draft(record_id, resource)


@mcp.tool()
def dantzig_create_configuration_lot(record_id: str, settings: PreparationLot) -> dict:
    """Save a workshop lot from a configuration, optionally in an existing Atlas project."""
    return atlas.create_configuration_lot(record_id, settings)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_record_csv(record_id: str) -> dict:
    """Get the CSV and relative download URL for a schedule, bill of materials or lot comparison."""
    return service.record_csv(record_id)


@mcp.tool()
def plan_from_parts(v: Literal[1], request_id: str, flow_id: str, origin: FamilyRef, scope: dict,
                    project: FamilyRef, payload: PartsPayload) -> dict:
    """Receive family parts as a native editable workshop plan and return its committed reference."""
    return handoffs.receive_parts(PartsDelivery(v=v, request_id=request_id, flow_id=flow_id, origin=origin,
                                                scope=scope, project=project, payload=payload))


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def family_delivery_get(request_id: str) -> dict:
    """Recover the last confirmed incoming delivery with its native reference."""
    return handoffs.delivery_get(request_id)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def dantzig_inventory_locations(query: str) -> dict:
    """Find inventory rooms or containers by name or path and return their family references."""
    return handoffs.inventory_locations(query)


@mcp.tool()
def dantzig_reserve_lot(record_id: str, location: FamilyRef, only_missing: bool = False) -> dict:
    """Reserve lot materials or just the remaining quantities, and save the inventory collection."""
    return handoffs.reserve(record_id, location, only_missing)


@mcp.tool()
def dantzig_track_lot_purchases(record_id: str, currency: str, order_ref: str, only_uncovered: bool = False) -> dict:
    """Track outstanding materials or just the portion still uncovered by reservations and linked purchases."""
    return handoffs.track_purchases(record_id, currency, order_ref, only_uncovered)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_lot_handoffs(record_id: str, summary: bool = False) -> list[dict] | dict:
    """Read workshop deliveries and optionally total the confirmed reservations by material line."""
    return handoffs.outgoing_for_plan(record_id, summary=summary)


@mcp.tool()
def dantzig_resume_lot_handoff(record_id: str, request_id: str) -> dict:
    """Recover or resend a lot delivery with the exact request and payload already stored for the plan."""
    return handoffs.resume_lot(record_id, request_id)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def dantzig_lot_purchase_receipts(record_id: str) -> dict:
    """Read confirmed purchase receipts from linked shipments and combine quantities with inventory reservations."""
    return handoffs.purchase_receipts(record_id)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_lot_draft(record_id: str) -> dict | None:
    """Read the saved working draft of a received lot, if it has one."""
    return lots.working_draft(record_id)


@mcp.tool()
def dantzig_save_lot_draft(record_id: str, draft: LotDraft) -> dict:
    """Save workshop edits and material assumptions at the original received lot address."""
    return lots.working_draft(record_id, draft)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_lot_readiness(draft: LotDraft) -> dict:
    """Find jobs held by material shortages, directly or through their predecessors, without running the solver."""
    return lots.readiness(draft)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_latest_lot_comparison(record_id: str) -> dict | None:
    """Find the most recent saved material comparison of this individual lot."""
    return lots.latest_comparison(record_id)


@mcp.tool()
def dantzig_reserve_shared_workshop_shortfall(record_id: str, lot_id: str, location: FamilyRef) -> dict:
    """Reserve quantities still unreserved for a participating lot at a family inventory location."""
    return workshop.reserve_shortfall(record_id, lot_id, location)


@mcp.tool()
def dantzig_track_shared_workshop_purchases(record_id: str, lot_id: str, request: SharedWorkshopPurchase) -> dict:
    """Track only the uncovered purchase quantities of a participating lot."""
    return workshop.track_shortfall(record_id, lot_id, request)


@mcp.tool()
def dantzig_recalculate_shared_workshop(record_id: str, seconds: float = 10) -> dict:
    """Compare a saved queue with a new run from its current source preparations and confirmed materials."""
    return workshop.recalculate(record_id, seconds)


@mcp.tool()
def dantzig_simulate_shared_workshop_closure(record_id: str, request: SharedWorkshopVariant) -> dict:
    """Save a resource closure variant, optionally preserving assignments that started before a cutoff."""
    return workshop.simulate_closure(record_id, request)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_latest_shared_workshop(record_id: str) -> dict | None:
    """Find the most recent shared workshop calculation that includes this lot."""
    return workshop.latest_for_lot(record_id)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_shared_workshop_calendar(record_id: str) -> dict:
    """Download the full dated shared workshop calendar."""
    return workshop.calendar_data(record_id)


@mcp.tool()
def dantzig_publish_shared_workshop_tables(record_id: str) -> dict:
    """Register a CSV in each source Atlas project with only that project's workshop assignments."""
    return atlas.publish_shared_tables(record_id)


@mcp.tool()
def dantzig_publish_shared_workshop_calendars(record_id: str) -> dict:
    """Register one calendar in each source Atlas project with its own orders."""
    return atlas.publish_shared_calendars(record_id)


@mcp.tool()
def dantzig_publish_shared_workshop_projects(record_id: str) -> dict:
    """Link the shared workshop schedule in each source lot's existing Atlas project."""
    return atlas.publish_shared_projects(record_id)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_shared_workshop_candidates(record_id: str) -> list[dict]:
    """List other original lots with saved preparation titles and counts of orders missing durations."""
    return lots.preparation_choices(record_id)


@mcp.tool()
def dantzig_schedule_shared_workshop(record_id: str, request: SharedWorkshop) -> dict:
    """Save a shared schedule with independent finishes, an optional date and current confirmed materials on request."""
    return workshop.schedule(record_id, request)


@mcp.tool()
def dantzig_repeat_lot(record_id: str, batch: LotRepeat) -> dict:
    """Create a new production batch from the saved workshop setup of an existing lot."""
    return lots.repeat_lot(record_id, batch)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_lot_variant_calendar(record_id: str) -> dict:
    """Export the dated variant's scheduled jobs as an iCalendar file."""
    return lots.variant_calendar(record_id)


@mcp.tool()
def dantzig_atlas_publish_lot_calendar(record_id: str) -> dict:
    """Register the dated variant's calendar in the lot's Atlas project."""
    return atlas.publish_variant_calendar(record_id)


@mcp.tool()
def dantzig_compare_lot(problem: dict, available: dict[str, float], available_at: Nonnegative = 0,
                        seconds: float = 10, arrival_by_line: dict[str, Nonnegative] | None = None,
                        only_available: bool = False, planning_start: NaiveDatetime | None = None,
                        variant_closures: list[ScenarioClosure] | None = None) -> dict:
    """Compare material scenarios with optional variant resource closures and a local workshop start time."""
    return lots.compare(LotComparison(problem=problem, available=available, available_at=available_at, seconds=seconds,
                                      arrival_by_line=arrival_by_line or {}, only_available=only_available,
                                      planning_start=planning_start, variant_closures=variant_closures or []))


@mcp.tool()
def dantzig_compare(base_id: str, variant_id: str, name: str | None = None) -> dict:
    """Save assignments, finish times and tardiness differences. schedule_impacts explains later finishes
    with closures, predecessors and shared-resource constraints in the recorded order, or marks unknowns."""
    return service.compare_runs(base_id, variant_id, name)


@mcp.tool()
def dantzig_records(query: str | None = None, received_lots: bool = False) -> list[dict]:
    """List persisted records with their addresses, or only original received workshop lots."""
    return service.catalog(query=query, received_lots=received_lots)


@mcp.tool()
def dantzig_record(record_id: str) -> dict:
    """Read a saved record and its family address, including its original inputs."""
    saved = service.load(record_id)
    knowledge.observe(saved["uri"])
    return saved


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_job_address(record_id: str, job: str) -> dict:
    """Return the family address of a job in a saved calculation, including its exact locator."""
    return service.job_address(record_id, job)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_references(record_id: str) -> list[dict]:
    """List references attached to a saved record, including their exact family addresses."""
    return service.list_references(record_id)


@mcp.tool()
def dantzig_save_reference(record_id: str, address: str, title: str = "") -> dict:
    """Attach a family address to a saved record. Keep the fragment to link to a specific location."""
    return service.save_reference(record_id, address, title)


@mcp.tool()
def dantzig_remove_reference(record_id: str, address: str) -> dict:
    """Remove an address from a record's saved references."""
    return service.remove_reference(record_id, address)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def dantzig_atlas_projects(query: str = "") -> dict:
    """Find Atlas project names and addresses for importing or linking workshop work."""
    return atlas.projects(query)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def dantzig_atlas_order_files(project_id: str, query: str = "", offset: int = 0,
                              file_format: Literal["csv", "json"] = "csv") -> dict:
    """Find registered order CSVs or planning JSON files in an Atlas project without opening their contents."""
    return atlas.order_files(project_id, query, offset, file_format)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def dantzig_atlas_draft(project_id: str) -> dict:
    """Start a scheduling draft from an existing shared project address."""
    return atlas.project_draft(project_id)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def dantzig_atlas_file_draft(file_id: str) -> dict:
    """Import an Atlas order CSV or planning JSON into an editable draft with links to its sources."""
    return atlas.file_draft(file_id)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def dantzig_atlas_append_orders(file_id: str, draft: dict) -> dict:
    """Append a registered CSV to a draft without saving it. Keep the existing units, jobs and calendar."""
    return atlas.append_orders(file_id, draft)


@mcp.tool()
def dantzig_atlas_publish(record_id: str) -> dict:
    """Create or reuse a shared project and attach the saved record's address."""
    return atlas.publish_project(record_id)


@mcp.tool()
def dantzig_atlas_publish_csv(record_id: str) -> dict:
    """Save a schedule, bill of materials or material comparison in the record's Atlas project."""
    return atlas.publish_csv(record_id)


@mcp.tool()
def dantzig_atlas_publish_problem(record_id: str) -> dict:
    """Register the full scheduling problem from a saved plan or run as a JSON file in its project."""
    return atlas.publish_problem(record_id)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def dantzig_family_search(query: str, offset: int = 0) -> dict:
    """Search the family's memory for exact addresses and available order CSVs."""
    return knowledge.search_family(query, offset)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True))
def dantzig_memory_status(record_id: str) -> dict:
    """Check whether the saved record has a card in central memory."""
    return knowledge.memory_status(record_id)


@mcp.tool()
def dantzig_publish_memory(record_id: str) -> dict:
    """Publish a saved record's address and summary to central memory."""
    return knowledge.publish(record_id)


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=True, openWorldHint=False))
def dantzig_knowledge_status() -> dict:
    """Report the local source and the status of optional central-memory address checks."""
    return knowledge.status()


register_configurator(mcp)


try:  # the skills this app carries, for the agent that connects
    from dantzig.hoard_link import skills as _family_skills
    _family_skills.attach(mcp, 'dantzig', root=__file__)
except Exception:  # noqa: BLE001 - the bridge works without them
    pass


def application():
    """The app's own route by itself, for the calls that arrive while it is closed. Making it writes nothing."""
    from fastapi import FastAPI

    from dantzig.agent_bridge import router
    app = FastAPI()
    app.include_router(router)
    return app


def main() -> None:
    """Serve over stdio through the app's own route: in the running app when it is open, here when it is closed. Either way what
    an agent does is in the history of the app, can be undone, and an agent that only proposes leaves a proposal."""
    from dantzig.hoard_link.bridge import CatalogBridge
    CatalogBridge(app="dantzig", service="dantzig-hoard", package="dantzig", default_port=5241, title="Dantzig's Hoard", root=__file__,
                  token_file=service.data_dir() / "mcp-token", default_timeout=3600, local=application).run_bridge()


if __name__ == "__main__":
    main()
