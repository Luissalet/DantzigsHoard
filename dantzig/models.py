from datetime import date, datetime
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, NaiveDatetime, ValidationInfo, model_validator

Nonnegative = Annotated[int, Field(strict=True, ge=0)]
Positive = Annotated[int, Field(strict=True, gt=0)]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FamilyRef(BaseModel):
    uri: str
    revision: str
    locator: str | None = None


class Part(BaseModel):
    line_id: str
    part_ref: FamilyRef
    quantity: float
    unit: str
    label: str | None = None


class Lot(Record):
    parts: list[Part]
    quantity: int
    requested_by: str | None = None
    origin: FamilyRef | None = None
    plan: FamilyRef | None = None
    project: FamilyRef | None = None
    scope: dict = Field(default_factory=lambda: {"sphere": "personal"})
    flow_id: str | None = None


class PartsPayload(BaseModel):
    name: str | None = None
    parts: list[Part] = Field(min_length=1)
    quantity: Nonnegative
    requested_by: date


class PartsDelivery(BaseModel):
    v: Literal[1]
    request_id: str
    flow_id: str
    origin: FamilyRef
    scope: dict
    project: FamilyRef
    payload: PartsPayload


class InventoryReservation(FamilyRef):
    only_missing: bool = False


class PurchaseTracking(BaseModel):
    currency: str
    order_ref: str
    only_uncovered: bool = False


UNIT_SECONDS = {
    **dict.fromkeys(("s", "sec", "seg", "second", "seconds", "segundo", "segundos"), 1),
    **dict.fromkeys(("m", "min", "minute", "minutes", "minuto", "minutos"), 60),
    **dict.fromkeys(("h", "hr", "hour", "hours", "hora", "horas"), 3600),
    **dict.fromkeys(("d", "day", "days", "día", "días", "dia", "dias"), 86400),
}


class Job(Record):
    id: str = Field(min_length=1)
    durations: dict[str, Positive]
    material_line: str | None = None
    material_lines: list[str] = Field(default_factory=list)
    release: Nonnegative = 0
    due: Nonnegative | None = None
    deadline: Nonnegative | None = None
    fixed_resource: str | None = None
    fixed_start: Nonnegative | None = None
    weight: Positive = 1
    family: str = ""
    after: list[str] = Field(default_factory=list)
    needs: dict[str, Positive] = Field(default_factory=dict)


class Unavailable(Record):
    start: Nonnegative
    end: Positive

    @model_validator(mode="after")
    def interval(self):
        if self.end <= self.start:
            raise ValueError("El fin del periodo sin disponibilidad debe ser posterior al inicio")
        return self


class RecurringUnavailable(Unavailable):
    every: Positive
    repetitions: Positive


class ReducedCapacity(Unavailable):
    capacity: Nonnegative = 0


class SharedCapacity(Record):
    """People or tools that several jobs use at once, whatever the machine."""
    id: str = Field(min_length=1)
    kind: Literal["operator", "tool"] = "operator"
    capacity: Positive = 1
    unavailability: list[ReducedCapacity] = Field(default_factory=list)


class Setup(Record):
    """Time to change from one family to another. ``None`` stands for any resource or family."""
    resource: str | None = None
    before: str | None = None
    after: str | None = None
    duration: Nonnegative


class WeeklyShift(Record):
    days: list[Annotated[int, Field(ge=0, le=6)]] = Field(min_length=1)
    start: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(pattern=r"^(([01]\d|2[0-3]):[0-5]\d|24:00)$")


class WorkCalendar(Record):
    """Opening hours by weekday (0 is Monday) from the instant the plan counts from. ``*`` covers every
    machine, person or tool without hours of its own. A shift that ends before it starts crosses midnight."""
    start: str
    weekly: dict[str, list[WeeklyShift]] = Field(default_factory=dict)
    holidays: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def dates(self):
        try:
            if datetime.fromisoformat(self.start).tzinfo is not None:
                raise ValueError
            for day in self.holidays:
                date.fromisoformat(day)
        except ValueError:
            raise ValueError("El calendario necesita un comienzo en hora local y festivos con formato AAAA-MM-DD") from None
        return self


class Problem(Record):
    name: str = Field(min_length=1)
    source_uri: str | None = None
    lot: Lot | None = None
    additional_sources: list[str] = Field(default_factory=list)
    unit: str = "minutos"
    resources: list[str] = Field(min_length=1)
    jobs: list[Job] = Field(min_length=1)
    unavailability: dict[str, list[Unavailable]] = Field(default_factory=dict)
    recurring_unavailability: dict[str, list[RecurringUnavailable]] = Field(default_factory=dict)
    family_change: Nonnegative = 0
    shared: list[SharedCapacity] = Field(default_factory=list)
    setups: list[Setup] = Field(default_factory=list)
    setup_occupies: bool = False
    setup_needs: dict[str, Positive] = Field(default_factory=dict)
    initial_family: dict[str, str] = Field(default_factory=dict)
    calendar: WorkCalendar | None = None
    horizon: Positive | None = None
    objective: Literal["tardiness_then_makespan", "makespan_then_tardiness"] = "tardiness_then_makespan"

    @model_validator(mode="after")
    def references(self, info: ValidationInfo):
        ids = [j.id for j in self.jobs]
        if len(set(ids)) != len(ids) or len(set(self.resources)) != len(self.resources):
            raise ValueError("Los identificadores de trabajos y recursos deben ser únicos")
        if any(not r.strip() for r in self.resources):
            raise ValueError("Cada recurso necesita un nombre")
        if (self.unavailability.keys() | self.recurring_unavailability.keys()) - set(self.resources):
            raise ValueError("Periodo sin disponibilidad para un recurso desconocido")
        pools = {pool.id: pool.capacity for pool in self.shared}
        if len(pools) != len(self.shared) or pools.keys() & set(self.resources):
            raise ValueError("Cada grupo de personas o útiles necesita un nombre propio, distinto del de los recursos")
        for owner, needs in [("Las preparaciones", self.setup_needs), *((j.id, j.needs) for j in self.jobs)]:
            for pool, amount in needs.items():
                if pool not in pools:
                    raise ValueError(f"{owner}: se pide «{pool}», que no está entre las personas y útiles")
                if amount > pools[pool]:
                    raise ValueError(f"{owner}: hacen falta {amount} de «{pool}» y solo hay {pools[pool]}")
        if any(rule.resource is not None and rule.resource not in self.resources for rule in self.setups) or (
                self.initial_family.keys() - set(self.resources)):
            raise ValueError("Preparación para un recurso desconocido")
        if self.calendar is not None:
            if self.unit.strip().casefold() not in UNIT_SECONDS:
                raise ValueError("El horario semanal necesita una unidad de tiempo: segundos, minutos, horas o días")
            if self.calendar.weekly.keys() - {"*", *self.resources, *pools}:
                raise ValueError("Horario semanal para un recurso desconocido")
        editable_lot = self.lot is not None and (info.context or {}).get("editable_lot", False)
        for j in self.jobs:
            if not j.durations and not editable_lot:
                raise ValueError(f"{j.id}: falta una duración para algún recurso")
            if set(j.durations) - set(self.resources):
                raise ValueError(f"{j.id}: duración para un recurso desconocido")
            if j.fixed_resource is not None and j.fixed_resource not in j.durations:
                raise ValueError(f"{j.id}: el recurso fijado no es compatible")
            if set(j.after) - set(ids) or j.id in j.after:
                raise ValueError(f"{j.id}: precedencia desconocida o sobre sí mismo")
        pending = {j.id: set(j.after) for j in self.jobs}
        ready = [key for key, parents in pending.items() if not parents]
        reached = set()
        while ready:
            key = ready.pop()
            reached.add(key)
            for child, parents in pending.items():
                if key in parents:
                    parents.remove(key)
                    if not parents:
                        ready.append(child)
        if len(reached) != len(ids):
            raise ValueError("Dependencias cíclicas o bloqueadas por un ciclo: " + ", ".join(sorted(set(ids)-reached)))
        return self


class SolveRequest(Record):
    problem: Problem
    seconds: float = Field(default=10, gt=0, allow_inf_nan=False)


class ScenarioClosure(Unavailable):
    resource: str


class LotAvailability(Record):
    available: dict[str, Annotated[float, Field(allow_inf_nan=False)]]
    available_at: Nonnegative = 0
    arrival_by_line: dict[str, Nonnegative] = Field(default_factory=dict)
    only_available: bool = False
    planning_start: NaiveDatetime | None = None
    variant_closures: list[ScenarioClosure] = Field(default_factory=list)


class LotComparison(SolveRequest, LotAvailability):
    pass


class LotDraft(LotAvailability):
    problem: dict


class SharedWorkshop(Record):
    other_id: str | None = None
    other_ids: list[str] = Field(default_factory=list)
    seconds: float = Field(default=10, gt=0, allow_inf_nan=False)
    name: str | None = None
    planning_start: NaiveDatetime | None = None
    refresh_materials: bool = False


class SharedWorkshopVariant(ScenarioClosure):
    cutoff: Nonnegative | None = None
    seconds: float = Field(default=10, gt=0, allow_inf_nan=False)


class SharedWorkshopPurchase(Record):
    currency: str = "EUR"
    order_ref: str = ""


class PreparationLot(Record):
    requested_by: date | None = None
    resource: str = "Preparation"
    project_id: str | None = None


class LotRepeat(Record):
    quantity: Positive
    requested_by: date | None = None
    name: str | None = None


class ImportOrders(Record):
    text: str
    name: str = "Pedidos"


class DuplicateJobs(Record):
    draft: dict
    job_ids: list[str]
    offset: Nonnegative = 0


class CompareRequest(Record):
    base_id: str
    variant_id: str
    name: str | None = None


class RecordReference(Record):
    address: str = Field(min_length=1)
    title: str = ""


class ExportRequest(Record):
    document: dict | list[dict]
    kind: Literal["problem", "results"] = "problem"
