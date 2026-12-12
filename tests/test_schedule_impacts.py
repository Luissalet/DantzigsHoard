from copy import deepcopy

from fastapi.testclient import TestClient

from dantzig.app import app
from dantzig.models import Problem
from dantzig.schedule_impacts import schedule_impacts
from dantzig.solver import verify


def workshop():
    return {"name": "Taller", "resources": ["Banco", "Mesa"], "jobs": [
        {"id": "A", "durations": {"Banco": 2}},
        {"id": "B", "durations": {"Mesa": 2}, "after": ["A"], "due": 4, "weight": 20},
        {"id": "C", "durations": {"Mesa": 2}, "release": 2, "due": 6},
    ]}


def test_one_closure_shifts_a_dependency_and_a_resource_neighbor(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    data = workshop()
    with TestClient(app) as client:
        base = client.post("/api/solve", json={"problem": data}).json()
        data["unavailability"] = {"Banco": [{"start": 0, "end": 1}]}
        variant = client.post("/api/solve", json={"problem": data}).json()
        saved = client.post("/api/comparisons", json={"base_id": base["id"], "variant_id": variant["id"]}).json()
        reopened = client.get("/api/records/" + saved["id"]).json()
        assert saved["changes"] == reopened["changes"] and len(saved["changes"]) == 3
        assert saved["schedule_impacts"] == reopened["schedule_impacts"]
        a, b, c = saved["schedule_impacts"]["jobs"]
        assert [(j["job"], j["finish_delta"], j["kind"]) for j in (a, b, c)] == [
            ("A", 1, "direct"), ("B", 1, "indirect"), ("C", 1, "indirect")]
        assert a["blockers"] == [{"kind": "closure", "resource": "Banco", "start": 0, "until": 1}]
        assert b["blockers"] == [{"kind": "precedence", "job": "A", "until": 3}]
        assert c["blockers"] == [{"kind": "resource", "job": "B", "resource": "Mesa", "gap": 0, "until": 5}]
        assert not any(j["unexplained_wait"] for j in (a, b, c))
        assert schedule_impacts(variant, base)["jobs"] == []
        assert schedule_impacts(variant, variant)["jobs"] == []


def run(problem, starts):
    model = Problem.model_validate(problem)
    rows = []
    for job in model.jobs:
        resource, duration = next(iter(job.durations.items()))
        rows.append({"job": job.id, "resource": resource, "start": starts[job.id], "end": starts[job.id] + duration})
    assert not verify(model, rows)
    return {"problem": model.model_dump(), "result": {"status": "feasible", "verified": True, "schedule": rows,
                                                       "makespan": max(row["end"] for row in rows)}}


def test_coincident_finish_without_shared_resource_or_dependency_is_not_a_cause():
    data = workshop()
    data["jobs"] = data["jobs"][:2]
    data["jobs"][1]["after"] = []
    base = run(data, {"A": 0, "B": 2})
    data["jobs"][0]["release"] = 1
    later = run(data, {"A": 1, "B": 3})
    a, b = schedule_impacts(base, later)["jobs"]
    assert a["blockers"] == [{"kind": "release", "until": 1}]
    assert b["kind"] == "unattributed" and b["blockers"] == [] and b["unexplained_wait"] == 1
    data["jobs"][1]["after"] = ["A"]
    a, b = schedule_impacts(base, run(data, {"A": 1, "B": 3}))["jobs"]
    assert b["kind"] == "direct" and b["blockers"][0]["kind"] == "new_precedence"


def test_recurrence_boundary_and_unexplained_wait():
    data = workshop()
    data["jobs"] = data["jobs"][:1]
    base = run(data, {"A": 5})
    data["recurring_unavailability"] = {"Banco": [{"start": 0, "end": 1, "every": 5, "repetitions": 2}]}
    impact, = schedule_impacts(base, run(data, {"A": 8}))["jobs"]
    assert impact["blockers"] == [{"kind": "closure", "resource": "Banco", "start": 5, "until": 6}]
    assert impact["unexplained_wait"] == 2
    data["recurring_unavailability"]["Banco"][0]["every"] = 7
    impact, = schedule_impacts(base, run(data, {"A": 8}))["jobs"]
    assert impact["blockers"] == [] and impact["unexplained_wait"] == 3


def test_changed_assignment_and_duration_do_not_inherit_the_wrong_calendar():
    data = workshop()
    data["jobs"] = data["jobs"][:1]
    base = run(data, {"A": 0})
    data["jobs"][0]["durations"] = {"Mesa": 4}
    data["unavailability"] = {"Mesa": [{"start": 0, "end": 1}]}
    variant = run(data, {"A": 1})
    impact, = schedule_impacts(base, variant)["jobs"]
    assert impact["duration_delta"] == 2 and impact["resource_changed"]
    assert not impact["blockers"] and impact["finish_delta"] == 3


def test_units_and_unverified_results_are_not_compared():
    base = run(workshop(), {"A": 0, "B": 2, "C": 4})
    variant = deepcopy(base)
    variant["problem"]["unit"] = "horas"
    assert schedule_impacts(base, variant) == {"status": "different_units", "jobs": []}
    for status in ("unknown", "infeasible"):
        variant["result"] = {"status": status, "schedule": []}
        assert schedule_impacts(base, variant) == {"status": "unverified", "jobs": []}


def test_resource_gap_and_reordered_jobs_do_not_invent_propagation():
    data = workshop()
    data["jobs"] = [{"id": job, "family": job, "durations": {"Mesa": 2}} for job in ("A", "B")]
    data["family_change"] = 1
    base = run(data, {"A": 0, "B": 3})
    a, b = schedule_impacts(base, run(data, {"A": 1, "B": 4}))["jobs"]
    assert a["kind"] == "unattributed"
    assert b["kind"] == "indirect" and b["blockers"][0]["gap"] == 1
    reordered, = schedule_impacts(base, run(data, {"A": 3, "B": 0}))["jobs"]
    assert reordered["kind"] == "unattributed"
    assert reordered["blockers"][0]["kind"] == "sequence"


def test_two_constraints_can_apply_to_the_same_slot():
    data = workshop()
    base = run(data, {"A": 0, "B": 2, "C": 4})
    data["jobs"][0]["fixed_start"] = 1
    data["unavailability"] = {"Mesa": [{"start": 2, "end": 3}]}
    a, b, _ = schedule_impacts(base, run(data, {"A": 1, "B": 3, "C": 5}))["jobs"]
    assert a["blockers"] == [{"kind": "fixed_start", "until": 1}]
    assert b["kind"] == "mixed" and b["finish_delta"] == 1
    assert [blocker["kind"] for blocker in b["blockers"]] == ["closure", "precedence"]
