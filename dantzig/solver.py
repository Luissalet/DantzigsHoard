"""Owned scheduling model, backed by the in-process CP-SAT library.

Time is integral, jobs cannot be interrupted, resources have unit capacity and
shared people and tools have a whole capacity. A changeover is a minimum elapsed
gap, or an operation that occupies the resource and its people when the problem
says so (``setup_occupies``).
"""
from time import perf_counter
from math import floor, isfinite, nextafter, inf
from datetime import date, datetime, timedelta

from .calendars import capacity_reductions, change_time, merge, opening_hours, shift_bounds, weekly_closures
from .lazy import lazy
from .models import UNIT_SECONDS, Problem

cp_model = lazy("ortools.sat.python.cp_model")          # brings pandas: half of what the app took to start


class VerificationError(RuntimeError):
    pass


def integer_bound(solver):
    value = solver.best_objective_bound
    # Bounds arrive as doubles; one downward ULP avoids claiming a stronger
    # bound through conversion noise. Both objectives are nonnegative integers.
    return max(0, floor(nextafter(value, -inf))) if isfinite(value) else None


def unavailable_intervals(problem, resource, horizon):
    for window in problem.unavailability.get(resource, []):
        if window.start < horizon:
            yield window.start, min(window.end, horizon)
    for window in problem.recurring_unavailability.get(resource, []):
        count = min(window.repetitions, (horizon - 1 - window.start) // window.every + 1)
        if count <= 0:
            continue
        if window.every <= window.end - window.start:
            yield window.start, min(window.end + (count - 1) * window.every, horizon)
        else:
            for index in range(count):
                offset = index * window.every
                yield window.start + offset, min(window.end + offset, horizon)
    yield from weekly_closures(problem, resource, horizon)


def overlaps_recurrence(window, start, end):
    first = max(0, (start - window.end) // window.every + 1)
    return first < window.repetitions and window.start + first * window.every < end


def blocked_periods(problem, resource, horizon):
    """Union of half-open unavailable intervals, clipped to this solve horizon."""
    return merge(unavailable_intervals(problem, resource, horizon))


def operations(problem, rows):
    """Every use of a shared pool as ``(pool, start, end, amount, owner)``: the jobs and their setups."""
    jobs = {job.id: job for job in problem.jobs}
    for row in rows:
        for pool, amount in jobs[row["job"]].needs.items():
            yield pool, row["start"], row["end"], amount, row["job"]
        if row.get("setup"):
            for pool, amount in problem.setup_needs.items():
                yield pool, row["setup"]["start"], row["setup"]["end"], amount, row["job"]


def shared_use(problem, rows, finish):
    """Work, peak and free capacity of each group of people or tools within the plan's span."""
    out = []
    for pool in problem.shared:
        uses = [(start, end, amount) for name, start, end, amount, _ in operations(problem, rows) if name == pool.id]
        marks = sorted({start for start, _, _ in uses})
        missing = sum((min(end, finish) - start) * taken for start, end, taken in capacity_reductions(problem, pool, max(finish, 1)) if start < finish)
        out.append({"id": pool.id, "kind": pool.kind, "capacity": pool.capacity,
                    "work": sum((end - start) * amount for start, end, amount in uses),
                    "available": pool.capacity * finish - missing,
                    "peak": max((sum(amount for start, end, amount in uses if start <= mark < end) for mark in marks), default=0)})
    return out


def schedule_summary(problem: Problem, schedule: list[dict], finish: int) -> dict:
    """Summarize due dates and productive use of capacity within the plan's actual span."""
    work = dict.fromkeys(problem.resources, 0)
    setup = dict.fromkeys(problem.resources, 0)
    due = {job.id: job.due for job in problem.jobs if job.due is not None}
    late = []
    for row in schedule:
        work[row["resource"]] += row["end"] - row["start"]
        if row.get("setup"):
            setup[row["resource"]] += row["setup"]["end"] - row["setup"]["start"]
        target = due.get(row["job"])
        if target is not None and row["end"] > target:
            late.append({"job": row["job"], "resource": row["resource"], "due": target,
                         "end": row["end"], "delay": row["end"] - target})
    resources = []
    for resource, scheduled in work.items():
        closed = sum(end - start for start, end in blocked_periods(problem, resource, finish))
        resources.append({"resource": resource, "work": scheduled, "available": finish - closed,
                          "unavailable": closed, **({"setup": setup[resource]} if problem.setup_occupies else {})})
    summary = {"due": len(due), "on_time": len(due) - len(late), "late": late, "resources": resources}
    if problem.shared:
        summary["shared"] = shared_use(problem, schedule, finish)
    return summary


def within_hours(problem, name, start, end):
    """Follow the shifts from ``start``: true when the opening hours cover the whole span without a break."""
    shifts = opening_hours(problem, name)
    if shifts is None:
        return True
    unit = timedelta(seconds=UNIT_SECONDS[problem.unit.strip().casefold()])
    origin = datetime.fromisoformat(problem.calendar.start)
    holidays = {date.fromisoformat(day) for day in problem.calendar.holidays}
    moment, finish = origin + start * unit, origin + end * unit
    while moment < finish:
        reached = moment
        for day in (moment.date() - timedelta(days=1), moment.date()):
            for shift in shifts:
                if day in holidays or day.weekday() not in shift.days:
                    continue
                opens, closes = shift_bounds(day, shift)
                if opens <= moment < closes:
                    reached = max(reached, closes)
        if reached == moment:
            return False
        moment = reached
    return True


def verify_shared(problem, rows):
    """Count people and tools at every start, against the capacity left at that time."""
    errors = []
    pools = {pool.id: pool for pool in problem.shared}
    uses = list(operations(problem, rows))
    for name, start, end, _, owner in uses:
        if not within_hours(problem, name, start, end):
            errors.append(f"{owner}: usa «{name}» fuera de su horario")
        marks = {start, *(w.start for w in pools[name].unavailability if start < w.start < end),
                 *(other for pool, other, _, _, _ in uses if pool == name and start < other < end)}
        for mark in marks:
            busy = sum(amount for pool, left, right, amount, _ in uses if pool == name and left <= mark < right)
            left = min([pools[name].capacity, *(w.capacity for w in pools[name].unavailability if w.start <= mark < w.end)])
            if busy > left:
                errors.append(f"{owner}: en {mark} se usan {busy} de «{name}» y hay {left}")
    return errors


def verify(problem: Problem, rows: list[dict]) -> list[str]:
    """Check a candidate independently of CP-SAT and its objective expression."""
    errors = []
    by_id = {r["job"]: r for r in rows}
    if len(by_id) != len(rows) or set(by_id) != {j.id for j in problem.jobs}:
        return ["Cada trabajo debe aparecer exactamente una vez"]
    jobs = {j.id: j for j in problem.jobs}
    for key, row in by_id.items():
        j = jobs[key]
        if row["resource"] not in j.durations:
            errors.append(f"{key}: recurso incompatible")
            continue
        if row["end"] - row["start"] != j.durations[row["resource"]]:
            errors.append(f"{key}: duración incorrecta")
        if row["start"] < j.release:
            errors.append(f"{key}: empieza antes de estar disponible")
        # Check the original windows, independently of the solver's merged union.
        resource = row["resource"]
        if (any(row["start"] < w.end and row["end"] > w.start for w in problem.unavailability.get(resource, []))
                or any(overlaps_recurrence(w, row["start"], row["end"])
                       for w in problem.recurring_unavailability.get(resource, []))):
            errors.append(f"{key}: ocupa un periodo sin disponibilidad de {row['resource']}")
        if not within_hours(problem, resource, row["start"], row["end"]):
            errors.append(f"{key}: trabaja fuera del horario de {resource}")
        if j.fixed_resource is not None and row["resource"] != j.fixed_resource:
            errors.append(f"{key}: no respeta el recurso fijado")
        if j.fixed_start is not None and row["start"] != j.fixed_start:
            errors.append(f"{key}: no respeta el inicio fijado")
        if j.deadline is not None and row["end"] > j.deadline:
            errors.append(f"{key}: incumple fecha límite obligatoria")
        if problem.horizon is not None and row["end"] > problem.horizon:
            errors.append(f"{key}: supera el horizonte")
        for parent in j.after:
            if by_id[parent]["end"] > row["start"]:
                errors.append(f"{key}: incumple precedencia de {parent}")
    for resource in problem.resources:
        ordered = sorted((r for r in rows if r["resource"] == resource), key=lambda r: r["start"])
        previous = [None, *ordered]
        for a, b in zip(previous, ordered):
            family = jobs[a["job"]].family if a else problem.initial_family.get(resource)
            gap = 0 if family is None else change_time(problem, resource, family, jobs[b["job"]].family)
            free = a["end"] if a else 0
            if b["start"] < free + gap:
                errors.append(f"{resource}: solapamiento o cambio de familia insuficiente")
            setup = b.get("setup")
            if problem.setup_occupies and (setup["end"] - setup["start"] if setup else 0) != gap:
                errors.append(f"{b['job']}: la preparación no dura lo que pide el cambio")
            if setup and (setup["start"] < free or setup["end"] > b["start"]):
                errors.append(f"{b['job']}: la preparación no cabe antes del pedido")
            if setup and (any(setup["start"] < w.end and setup["end"] > w.start for w in problem.unavailability.get(resource, []))
                          or any(overlaps_recurrence(w, setup["start"], setup["end"])
                                 for w in problem.recurring_unavailability.get(resource, []))
                          or not within_hours(problem, resource, setup["start"], setup["end"])):
                errors.append(f"{b['job']}: la preparación ocupa un periodo cerrado de {resource}")
    return errors + verify_shared(problem, rows)


def longest_change(problem):
    return max([problem.family_change, *(rule.duration for rule in problem.setups)])


def default_horizon(problem):
    """Late enough for any sensible plan: the work of every job in a row, through closures and shifts."""
    change = longest_change(problem)
    pools = {pool.id: pool for pool in problem.shared}
    start = max([max(j.release, j.fixed_start or 0) for j in problem.jobs]
                + [w.end for periods in problem.unavailability.values() for w in periods]
                + [w.end + (w.repetitions - 1) * w.every
                   for periods in problem.recurring_unavailability.values() for w in periods]
                + [w.end for pool in problem.shared for w in pool.unavailability])
    if problem.calendar is None:
        return start + sum(max(j.durations.values()) for j in problem.jobs) + change * (len(problem.jobs) - 1 + bool(problem.initial_family))
    week = 7 * 86400 // UNIT_SECONDS[problem.unit.strip().casefold()] or 1
    reach = start + 8 * week + 4 * sum(max(j.durations.values()) + change for j in problem.jobs)
    closed = {name: merge(unavailable_intervals(problem, name, reach)) for name in problem.resources}
    missing = {name: capacity_reductions(problem, pool, reach) for name, pool in pools.items()}

    def fit(moment, duration, resource, needs):
        busy = merge([*closed[resource], *((left, right) for name, amount in needs.items()
                                           for left, right, taken in missing[name] if pools[name].capacity - taken < amount)])
        for left, right in busy:
            if moment + duration <= left:
                return moment
            if moment < right:
                moment = right
        return moment

    moment = start
    for job in problem.jobs:
        ends = []
        for resource, duration in job.durations.items():
            ready = fit(moment, change, resource, problem.setup_needs) + change if change else moment
            ends.append(fit(ready, duration, resource, job.needs) + duration)
        reachable = [end for end in ends if end < reach]
        moment = max(reachable, default=moment)
    return moment + week


def solve(problem: Problem, seconds: float = 10) -> dict:
    horizon = problem.horizon or default_horizon(problem)
    model = cp_model.CpModel()
    starts, ends, choices, setups = {}, {}, {}, {}
    demands = {pool.id: [] for pool in problem.shared}
    for j in problem.jobs:
        starts[j.id] = model.new_int_var(0, horizon, f"start_{j.id}")
        ends[j.id] = model.new_int_var(0, horizon, f"end_{j.id}")
        model.add(starts[j.id] >= j.release)
        if j.deadline is not None:
            model.add(ends[j.id] <= j.deadline)
        selected = []
        for r in j.durations:
            choices[j.id, r] = model.new_bool_var(f"use_{j.id}_{r}")
            selected.append(choices[j.id, r])
        model.add_exactly_one(selected)
        if j.fixed_resource is not None:
            model.add(choices[j.id, j.fixed_resource] == 1)
        if j.fixed_start is not None:
            model.add(starts[j.id] == j.fixed_start)
        if j.needs:
            size = model.new_int_var(0, horizon, f"size_{j.id}")
            model.add(size == sum(duration * choices[j.id, r] for r, duration in j.durations.items()))
            whole = model.new_interval_var(starts[j.id], size, ends[j.id], f"work_{j.id}")
            for pool, amount in j.needs.items():
                demands[pool].append((whole, amount))
    for j in problem.jobs:
        for parent in j.after:
            model.add(starts[j.id] >= ends[parent])
    for r in problem.resources:
        eligible = [j for j in problem.jobs if r in j.durations]
        intervals, arcs = [], []
        empty = model.new_bool_var(f"empty_{r}")
        arcs.append((0, 0, empty))
        uses = [choices[j.id, r] for j in eligible]
        model.add(sum(uses) == 0).only_enforce_if(empty)
        model.add(sum(uses) >= 1).only_enforce_if(empty.Not())
        changing = {}
        for i, j in enumerate(eligible, 1):
            use = choices[j.id, r]
            intervals.append(model.new_optional_interval_var(starts[j.id], j.durations[r], ends[j.id], use, f"slot_{j.id}_{r}"))
            arcs.append((i, i, use.Not()))
            first = model.new_bool_var(f"first_{r}_{i}")
            arcs.append((0, i, first))
            if r in problem.initial_family:
                change = change_time(problem, r, problem.initial_family[r], j.family)
                model.add(starts[j.id] >= change).only_enforce_if(first)
                changing.setdefault(j.id, []).append((first, change, None))
            arcs.append((i, 0, model.new_bool_var(f"last_{r}_{i}")))
            for k, other in enumerate(eligible, 1):
                if i == k:
                    continue
                arc = model.new_bool_var(f"next_{r}_{i}_{k}")
                arcs.append((i, k, arc))
                gap = change_time(problem, r, j.family, other.family)
                model.add(starts[other.id] >= ends[j.id] + gap).only_enforce_if(arc)
                changing.setdefault(other.id, []).append((arc, gap, j.id))
        if problem.setup_occupies:
            for key, options in changing.items():
                options = [option for option in options if option[1]]
                if not options:
                    continue
                present = model.new_bool_var(f"setup_{key}_{r}")
                model.add(sum(arc for arc, _, _ in options) == present)
                begin, finish, size = (model.new_int_var(0, horizon, f"setup_{part}_{key}_{r}") for part in ("start", "end", "size"))
                model.add(size == sum(gap * arc for arc, gap, _ in options))
                slot = model.new_optional_interval_var(begin, size, finish, present, f"setup_slot_{key}_{r}")
                model.add(finish <= starts[key]).only_enforce_if(present)
                for arc, _, parent in options:
                    if parent is not None:
                        model.add(begin >= ends[parent]).only_enforce_if(arc)
                intervals.append(slot)
                setups[key, r] = (present, begin, finish)
                for pool, amount in problem.setup_needs.items():
                    demands[pool].append((slot, amount))
        for i, (start, end) in enumerate(blocked_periods(problem, r, horizon)):
            intervals.append(model.new_interval_var(start, end - start, end, f"unavailable_{r}_{i}"))
        model.add_no_overlap(intervals)
        model.add_circuit(arcs)
    for pool in problem.shared:
        uses = demands[pool.id]
        if not uses:
            continue
        for i, (start, end, taken) in enumerate(capacity_reductions(problem, pool, horizon)):
            uses.append((model.new_interval_var(start, end - start, end, f"missing_{pool.id}_{i}"), taken))
        model.add_cumulative([interval for interval, _ in uses], [amount for _, amount in uses], pool.capacity)
    makespan = model.new_int_var(0, horizon, "makespan")
    model.add_max_equality(makespan, list(ends.values()))
    terms = []
    for j in problem.jobs:
        if j.due is not None:
            late = model.new_int_var(0, horizon, f"late_{j.id}")
            model.add_max_equality(late, [0, ends[j.id] - j.due])
            terms.append(j.weight * late)
    tardiness = sum(terms)
    primary, secondary = (tardiness, makespan) if problem.objective == "tardiness_then_makespan" else (makespan, tardiness)
    model.minimize(primary)
    error = model.validate()
    if error:
        raise ValueError(f"El modelo no es representable: {error}")
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = seconds
    solver.parameters.num_workers = 1
    started = perf_counter()
    status = solver.solve(model)
    bounds = {"primary": integer_bound(solver), "secondary": None}
    if status == cp_model.OPTIMAL:
        # Fix only a proven primary optimum; never label a secondary optimum
        # under an unproven first-stage choice as globally lexicographic optimal.
        primary_value = solver.value(primary)
        bounds["primary"] = primary_value
        model.add(primary == primary_value)
        model.minimize(secondary)
        remaining = seconds - (perf_counter() - started)
        status = cp_model.FEASIBLE
        if remaining > 0:
            second = cp_model.CpSolver()
            second.parameters.max_time_in_seconds = remaining
            second.parameters.num_workers = 1
            second_status = second.solve(model)
            bounds["secondary"] = second.value(secondary) if second_status == cp_model.OPTIMAL else integer_bound(second)
            if second_status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
                solver, status = second, second_status
        # Otherwise retain the first-stage incumbent and report feasible.
    result = {"status": solver.status_name(status).lower(), "objective": problem.objective,
              "unit": problem.unit, "horizon": horizon, "seconds": perf_counter() - started,
              "scope": "Trabajos indivisibles, recursos exclusivos y periodos sin disponibilidad; tiempos enteros y "
                       + ("preparaciones que ocupan el recurso." if problem.setup_occupies else "cambios de familia como separación mínima."),
              "schedule": []}
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        result["message"] = "No existe un plan dentro de las condiciones y horizonte indicados" if status == cp_model.INFEASIBLE else "La búsqueda terminó sin determinar una solución"
        return result
    rows = [{"job": j.id, "resource": next(r for r in j.durations if solver.value(choices[j.id, r])),
             "start": solver.value(starts[j.id]), "end": solver.value(ends[j.id])} for j in problem.jobs]
    for row in rows:
        setup = setups.get((row["job"], row["resource"]))
        if setup and solver.value(setup[0]):
            row["setup"] = {"start": solver.value(setup[1]), "end": solver.value(setup[2])}
    failures = verify(problem, rows)
    if failures:
        raise VerificationError(f"La comprobación independiente rechazó el plan: {failures}")
    result.update(schedule=rows, verified=True, makespan=max(r["end"] for r in rows),
                  weighted_tardiness=sum(j.weight * max(0, rows[i]["end"] - j.due) for i, j in enumerate(problem.jobs) if j.due is not None),
                  objective_bound=None, objective_bounds=bounds)
    result["summary"] = schedule_summary(problem, rows, result["makespan"])
    if problem.recurring_unavailability or problem.calendar:
        result["closed_periods"] = {
            resource: [{"start": start, "end": end} for start, end in blocked_periods(problem, resource, result["makespan"])]
            for resource in problem.resources
        }
    if problem.shared:
        result["shared_closed_periods"] = {
            pool.id: [{"start": start, "end": end, "capacity": pool.capacity - taken}
                      for start, end, taken in capacity_reductions(problem, pool, max(result["makespan"], 1))]
            for pool in problem.shared
        }
    return result
