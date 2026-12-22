"""Plain tasks become a dated plan, saved plans change in place, and an agent's changes wait for the person."""
import pytest

from dantzig import fit, orders, plan_proposals, service


@pytest.fixture(autouse=True)
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    plan_proposals.proposals.close()
    monkeypatch.setattr(plan_proposals.proposals, "data_dir", tmp_path)
    yield tmp_path
    plan_proposals.proposals.close()


def test_tasks_that_fit_and_tasks_that_do_not():
    tasks = [{"title": "Memoria", "hours": 5, "due": "2026-12-24"}, {"title": "Anexos", "hours": 2, "due": "2026-12-23", "after": []}]
    ok = fit.plan_tasks(tasks, hours_per_day=4, start="2026-12-22T08:00:00")
    assert ok["answer"]["verdict"] == "yes" and [row["late_minutes"] for row in ok["tasks"]] == [0, 0]
    tight = fit.plan_tasks(tasks, hours_per_day=1, start="2026-12-22T08:00:00")
    assert tight["answer"]["verdict"] == "no" and "Memoria" in tight["answer"]["text"]["es"]
    assert any(fact["label"]["es"] == "Faltan" for fact in tight["answer"]["facts"])
    saved = service.load(tight["run_id"])
    assert saved["kind"] == "run" and saved["fit"]["hours_per_day"] == 1


def test_a_written_list_is_read_with_its_lengths_and_dates():
    from datetime import date
    rows = fit.normalise("Pendiente:\n- [ ] Informe final (3 h) para 24/12\n- [x] Hecho (1 h)\n- Llamar a Reyes 15 min\n", date(2026, 12, 22), 60)
    assert [(row["title"], row["minutes"]) for row in rows] == [("Informe final", 180), ("Llamar a Reyes", 15)]
    assert rows[0]["due"].isoformat() == "2026-12-25T00:00:00" and rows[1]["due"] is None


def test_any_table_with_tasks_is_a_plan_and_plans_come_back_from_their_own_table():
    plan = orders.import_table("tarea;horas;entrega\nLijar;1,5;2099-01-02\nPintar;2;\n", "Casa")
    assert plan["jobs"][0]["durations"] == {"Yo": 90} and plan["jobs"][0]["due"] > 0
    original = service.example()
    again = orders.import_csv(orders.export_csv(original), original["name"])
    assert [job["durations"] for job in again["jobs"]] == [job["durations"] for job in original["jobs"]]


def test_an_agent_edits_a_plan_and_the_person_keeps_half():
    plan = service.save_problem(service.example())
    store, uri = plan_proposals.proposals, plan["uri"]
    pid = store.open(uri, "Ajusta las entregas", agent="faustus")["id"]
    store.add(pid, [{"path": "jobs/A/due", "after": 20, "reason": "El cliente lo pide el lunes"}, {"path": "jobs/B/durations/Máquina 1", "after": 5},
                    {"path": "jobs/F/family", "after": "a"}])
    assert service.plan_body(plan["id"])["jobs"][0]["due"] == 12
    changes = store.get(pid)["changes"]
    store.decide(pid, keep=[changes[0]["id"], changes[1]["id"]], discard=[changes[2]["id"]])
    jobs = {job["id"]: job for job in service.plan_body(plan["id"])["jobs"]}
    assert (jobs["A"]["due"], jobs["B"]["durations"]["Máquina 1"], jobs["F"]["family"]) == (20, 5, "b")
    store.undo(pid, [changes[0]["id"]])
    assert service.plan_body(plan["id"])["jobs"][0]["due"] == 12
    assert len(service.plan_revisions(plan["id"])) == 3


def test_a_tool_call_in_a_proposal_is_rehearsed_and_changes_nothing():
    from fastapi.testclient import TestClient
    from dantzig import agent_bridge
    from dantzig.app import app
    client = TestClient(app)
    plan = service.save_problem(service.example())
    headers = {"Authorization": f"Bearer {agent_bridge.token()}", "X-Hoard-Mode": "propose", "X-Agent-Session": "s1"}
    answer = client.post("/api/agent/call", headers=headers, json={"name": "dantzig_edit_plan", "reason": "Quitar F y retrasar C", "arguments": {
        "plan_id": plan["id"], "jobs": [{"id": "C", "due": 30}, {"id": "G", "durations": {"Máquina 2": 4}, "after": ["C"]}], "remove_jobs": ["F"]}}).json()
    assert answer["proposal"]["applied"] is False, answer
    assert len(service.plan_body(plan["id"])["jobs"]) == 6
    found = client.get("/api/family/proposals", params={"uri": plan["uri"]}).json()["proposals"][0]
    whole = client.get(f"/api/family/proposals/{found['id']}").json()
    whole = whole.get("proposal", whole)
    assert {change["path"] for change in whole["changes"]} == {"jobs/C/due", "jobs/F", "jobs/G"}
    kept = client.post(f"/api/family/proposals/{found['id']}/decide", json={"keep": "all"}).json()
    assert kept["ok"] and [job["id"] for job in service.plan_body(plan["id"])["jobs"]] == ["A", "B", "C", "D", "E", "G"]


@pytest.mark.parametrize("by_tool", [False, True])
def test_a_removed_job_comes_back_with_what_waited_for_it(by_tool):
    from fastapi.testclient import TestClient
    from dantzig import agent_bridge
    from dantzig.app import app
    problem = service.example()
    problem["jobs"][1]["after"], problem["jobs"][3]["after"] = ["A"], ["A", "C"]
    plan = service.save_problem(problem)
    before, store = service.plan_body(plan["id"])["jobs"], plan_proposals.proposals
    if by_tool:
        TestClient(app).post("/api/agent/call", headers={"Authorization": f"Bearer {agent_bridge.token()}", "X-Hoard-Mode": "propose", "X-Agent-Session": "s2"},
                             json={"name": "dantzig_edit_plan", "reason": "Quitar A", "arguments": {"plan_id": plan["id"], "remove_jobs": ["A"]}})
        pid = store.list(uri=plan["uri"])["proposals"][0]["id"]
    else:
        pid = store.open(plan["uri"], "Quitar A", changes=[{"path": "jobs/A", "op": "delete"}])["id"]
    store.decide(pid, keep="all")
    now = {job["id"]: job for job in service.plan_body(plan["id"])["jobs"]}
    assert "A" not in now and (now["B"]["after"], now["D"]["after"]) == ([], ["C"])
    undone = store.undo(pid)
    assert undone["conflicts"] == [] and service.plan_body(plan["id"])["jobs"] == before


def test_several_edits_at_once_all_stay():
    from concurrent.futures import ThreadPoolExecutor
    plan = service.save_problem(service.example())
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda job: service.edit_plan(plan["id"], jobs=[{"id": job, "due": 77}]), "ABCDEF"))
    assert [job["due"] for job in service.plan_body(plan["id"])["jobs"]] == [77] * 6
    assert len(service.plan_revisions(plan["id"])) == 6


def test_a_removed_job_leaves_no_dangling_dependency():
    problem = service.example()
    problem["jobs"][1]["after"] = ["A"]
    plan = service.save_problem(problem)
    service.edit_plan(plan["id"], remove_jobs=["A"])
    assert service.plan_body(plan["id"])["jobs"][0]["after"] == []
