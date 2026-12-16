"""People and tools shared between machines, setups that occupy them, and weekly hours, against answers worked out by hand
or by exhaustive search."""
import itertools

import pytest

from dantzig.models import Problem
from dantzig.solver import solve, verify


def plan(jobs, **options):
    return Problem.model_validate({"name": "Invented workshop", "unit": "min", "jobs": jobs, "resources": ["M1", "M2"], **options})


def job(key, duration, resource=None, **options):
    durations = {resource: duration} if resource else {"M1": duration, "M2": duration}
    return {"id": key, "durations": durations, **options}


def rows(result):
    return {row["job"]: row for row in result["schedule"]}


def test_one_operator_puts_two_machines_in_a_row():
    jobs = [job("A", 5, "M1", needs={"Ana": 1}), job("B", 7, "M2", needs={"Ana": 1})]
    alone = solve(plan([job("A", 5, "M1"), job("B", 7, "M2")]), 5)
    shared = solve(plan(jobs, shared=[{"id": "Ana"}]), 5)
    assert alone["makespan"] == 7 and shared["makespan"] == 12
    assert shared["status"] == "optimal"
    assert shared["summary"]["shared"] == [{"id": "Ana", "kind": "operator", "capacity": 1, "work": 12, "available": 12, "peak": 1}]


def test_capacity_reduction_leaves_fewer_people():
    jobs = [job(key, 4, machine, needs={"People": 1}) for key, machine in (("A", "M1"), ("B", "M2"))]
    pool = {"id": "People", "capacity": 2, "unavailability": [{"start": 0, "end": 10, "capacity": 1}]}
    result = solve(plan(jobs, shared=[pool]), 5)
    assert result["makespan"] == 8
    tight = {**pool, "unavailability": [{"start": 0, "end": 3}, {"start": 2, "end": 10, "capacity": 1}]}
    assert solve(plan(jobs, shared=[tight]), 5)["makespan"] == 11


@pytest.mark.parametrize("seed", range(6))
def test_shared_tool_matches_exhaustive_search(seed):
    sizes = [(3 + seed, "M1", 1), (2 + seed % 3, "M2", 1), (4, "M1", 0), (5 - seed % 2, "M2", 1)]
    jobs = [job(str(index), size, machine, needs={"Fixture": 1} if need else {}) for index, (size, machine, need) in enumerate(sizes)]
    best = None
    for order in itertools.permutations(range(4)):              # semi-active schedules: each job as early as its order allows
        free, tool, end = {"M1": 0, "M2": 0}, 0, 0
        for index in order:
            size, machine, need = sizes[index]
            start = max(free[machine], tool if need else 0)
            free[machine] = start + size
            tool = start + size if need else tool
            end = max(end, start + size)
        best = end if best is None else min(best, end)
    result = solve(plan(jobs, shared=[{"id": "Fixture", "kind": "tool"}]), 5)
    assert (result["status"], result["makespan"]) == ("optimal", best)


def test_setup_occupies_the_machine_and_its_operator():
    jobs = [job("A", 4, "M1", family="red"), job("B", 4, "M1", family="blue"), job("C", 9, "M2", needs={"Ana": 1})]
    options = {"family_change": 3, "shared": [{"id": "Ana"}], "unavailability": {"M1": [{"start": 4, "end": 10}]}}
    gap = solve(plan(jobs, **options), 5)
    assert rows(gap)["B"]["end"] in (4, 14) and gap["makespan"] == 14, "the gap passes while the machine is closed"
    busy = solve(plan(jobs, **options, setup_occupies=True, setup_needs={"Ana": 1}), 5)
    assert busy["status"] == "optimal" and busy["makespan"] == 17
    second = next(row for row in busy["schedule"] if row.get("setup"))
    assert second["setup"]["start"] >= 10 and second["setup"]["end"] - second["setup"]["start"] == 3
    ana = rows(busy)["C"]
    assert second["setup"]["end"] <= ana["start"] or ana["end"] <= second["setup"]["start"]
    assert next(row for row in busy["summary"]["resources"] if row["resource"] == "M1")["setup"] == 3


def test_setup_times_depend_on_the_order():
    jobs = [job(key, 1, "M1", family=key) for key in ("white", "grey", "black")]
    rules = [{"before": "white", "after": "grey", "duration": 1}, {"before": "grey", "after": "black", "duration": 1}]
    result = solve(plan(jobs, family_change=20, setups=rules, setup_occupies=True), 5)
    assert [row["job"] for row in sorted(result["schedule"], key=lambda row: row["start"])] == ["white", "grey", "black"]
    assert result["makespan"] == 5
    started = solve(plan(jobs, family_change=20, setups=rules, setup_occupies=True, initial_family={"M1": "black"}), 5)
    assert min(started["schedule"], key=lambda row: row["start"])["job"] == "black", "the machine already holds black"
    assert started["makespan"] == 24
    wash = solve(plan([job("A", 2, "M1", family="x"), job("B", 2, "M1", family="x")], setups=[{"before": "x", "after": "x", "duration": 4}]), 5)
    assert wash["makespan"] == 8


def test_weekly_hours_holidays_and_a_night_shift():
    # Friday 8 January 2027, 13:00. Hours 08:00-14:00 from Monday to Friday; Monday is a holiday.
    calendar = {"start": "2027-01-08T13:00:00", "weekly": {"*": [{"days": [0, 1, 2, 3, 4], "start": "08:00", "end": "14:00"}]}}
    jobs = [job("A", 60, "M1"), job("B", 90, "M1", after=["A"])]
    result = solve(plan(jobs, calendar=calendar), 5)
    monday = 3 * 1440 - 5 * 60
    assert (rows(result)["A"]["start"], rows(result)["B"]["start"]) == (0, monday)
    later = solve(plan(jobs, calendar={**calendar, "holidays": ["2027-01-11"]}), 5)
    assert rows(later)["B"]["start"] == monday + 1440
    night = {"start": "2027-01-08T13:00:00", "weekly": {"M1": [{"days": [4], "start": "22:00", "end": "06:00"}]}}
    crossing = solve(plan([job("N", 8 * 60, "M1")], calendar=night), 5)
    assert rows(crossing)["N"]["start"] == 9 * 60 and crossing["status"] == "optimal"


def test_an_operator_with_shorter_hours_than_the_machine():
    calendar = {"start": "2027-01-04T06:00:00", "weekly": {"M1": [{"days": [0], "start": "06:00", "end": "22:00"}],
                                                          "Ana": [{"days": [0], "start": "09:00", "end": "11:00"}, {"days": [0], "start": "12:00", "end": "15:00"}]}}
    result = solve(plan([job("A", 150, "M1", needs={"Ana": 1}), job("B", 30, "M1")], calendar=calendar, shared=[{"id": "Ana"}]), 5)
    assert rows(result)["A"]["start"] == 6 * 60
    assert result["shared_closed_periods"]["Ana"][0] == {"start": 0, "end": 180, "capacity": 0}


def test_the_checker_rejects_what_the_solver_must_not_return():
    problem = plan([job("A", 5, "M1", needs={"Ana": 1}), job("B", 5, "M2", needs={"Ana": 1})], shared=[{"id": "Ana"}],
                   calendar={"start": "2027-01-04T08:00:00", "weekly": {"M2": [{"days": [0], "start": "08:00", "end": "09:00"}]}})
    together = [{"job": "A", "resource": "M1", "start": 0, "end": 5}, {"job": "B", "resource": "M2", "start": 3, "end": 8}]
    assert any("Ana" in error for error in verify(problem, together))
    outside = [{"job": "A", "resource": "M1", "start": 0, "end": 5}, {"job": "B", "resource": "M2", "start": 58, "end": 63}]
    assert any("horario" in error for error in verify(problem, outside))


@pytest.mark.parametrize("options", [
    {"jobs": [job("A", 1, needs={"Nobody": 1})]},
    {"jobs": [job("A", 1, needs={"Ana": 2})], "shared": [{"id": "Ana"}]},
    {"jobs": [job("A", 1)], "shared": [{"id": "M1"}]},
    {"jobs": [job("A", 1)], "calendar": {"start": "2027-01-04T08:00:00", "weekly": {"M9": []}}},
    {"jobs": [job("A", 1)], "calendar": {"start": "someday"}},
])
def test_contradictory_input_is_explained(options):
    jobs = options.pop("jobs")
    with pytest.raises(ValueError):
        plan(jobs, **options)
