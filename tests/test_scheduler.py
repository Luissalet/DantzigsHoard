import itertools
import json
import random
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from dantzig.models import Problem
from dantzig.solver import solve, verify
from dantzig.service import example
from dantzig.app import app


def exhaustive(p):
    best = None
    for order in itertools.permutations(p.jobs):
        for assignment in itertools.product(*(list(j.durations) for j in order)):
            finish = {r: 0 for r in p.resources}
            previous = {}
            late = 0
            for j, r in zip(order, assignment):
                gap = p.family_change if r in previous and previous[r] != j.family else 0
                end = max(j.release, finish[r] + gap) + j.durations[r]
                late += j.weight * max(0, end - j.due) if j.due is not None else 0
                finish[r], previous[r] = end, j.family
            value = (late, max(finish.values())) if p.objective=='tardiness_then_makespan' else (max(finish.values()),late)
            best = value if best is None else min(best, value)
    return best


def test_research_example():
    result = solve(Problem(**example()))
    assert result['status'] == 'optimal'
    assert (result['weighted_tardiness'], result['makespan']) == (4, 19)


@pytest.mark.parametrize('seed', range(12))
def test_against_independent_enumeration(seed):
    rng = random.Random(seed)
    p = Problem(name='inventado', resources=['r1','r2'], family_change=rng.randrange(4), jobs=[
        dict(id=str(i), durations={r:rng.randint(1,7) for r in ['r1','r2'] if r == 'r1' or rng.randrange(2)},
             family=str(rng.randrange(2)), release=rng.randrange(5), due=rng.randrange(4,15),weight=rng.randint(1,3)) for i in range(4)])
    for objective in ['tardiness_then_makespan','makespan_then_tardiness']:
        p.objective=objective
        r = solve(p)
        assert r['status'] == 'optimal'
        value=(r['weighted_tardiness'],r['makespan']) if objective=='tardiness_then_makespan' else (r['makespan'],r['weighted_tardiness'])
        assert value == exhaustive(p)


def test_deadlines_precedence_and_impossibility():
    p = Problem(name='cadena',resources=['r'],jobs=[dict(id='A',durations={'r':3}),dict(id='B',durations={'r':2},after=['A'],release=4,deadline=6)])
    r = solve(p)
    assert r['status'] == 'optimal'
    assert {x['job']:x for x in r['schedule']}['B']['start'] == 4
    p.jobs[1].deadline = 4
    assert solve(p)['status'] == 'infeasible'
    p.jobs[0].after = ['B']
    assert solve(p)['status'] == 'infeasible'


def test_reverse_objective_and_verifier():
    p = Problem(**example());p.objective='makespan_then_tardiness'
    r = solve(p)
    assert r['makespan'] <= 18
    r['schedule'][0]['start'] = -1
    assert verify(p,r['schedule'])


def test_large_horizon_avoids_lexicographic_scaling_overflow():
    p=Problem(name='escala grande',resources=['r'],horizon=3_000_000_000,
              jobs=[dict(id='A',durations={'r':2_000_000_000},due=1,weight=1000)])
    for objective in ['tardiness_then_makespan','makespan_then_tardiness']:
        p.objective=objective
        r=solve(p)
        assert r['status']=='optimal'
        assert r['makespan']==2_000_000_000
        assert r['weighted_tardiness']==1_999_999_999_000
        assert r['objective_bound'] is None
        assert r['objective_bounds']['secondary'] is not None
        assert all(isinstance(v,int) for v in r['objective_bounds'].values())


@pytest.mark.parametrize('mutate', [lambda p:p.update(extra=True), lambda p:p['jobs'][0]['durations'].update({'Máquina 1': True}), lambda p:p['jobs'][0].update(after=['missing']),lambda p:p['resources'].append(p['resources'][0])])
def test_reject_invalid_input(mutate):
    p = example();mutate(p)
    with pytest.raises(ValidationError):Problem(**p)


def test_http_persistence_reopen_and_export(tmp_path,monkeypatch):
    monkeypatch.setenv('DANTZIG_DATA',str(tmp_path))
    with TestClient(app) as c:
        p=c.get('/api/example').json()
        saved=c.post('/api/problems',json=p).json()
        run=c.post('/api/solve',json={'problem':p}).json()
        assert run['result']['verified']
        assert c.get('/api/records/'+run['id']).json()['problem']==p
        assert c.get('/api/records/'+saved['id']).json()['name']==p['name']
        assert len(c.get('/api/records').json())==2
        assert c.get('/api/records/missing').status_code==404
        assert c.post('/api/solve',json={'problem':p,'seconds':-1}).status_code==422
        assert c.post('/api/validate',json=p).json()==p
        p['jobs'][0]['after']=['B'];p['jobs'][1]['after']=['A']
        rejected=c.post('/api/validate',json=p)
        assert rejected.status_code==422 and 'cíclicas' in rejected.text
        assert c.get('/').status_code==200
        html=c.get('/').text
        assert 'data-hoard-app="dantzig"' in html
        assert html.index('/static/hoard-theme.css') < html.index('/static/planner.css')
        assert c.get('/static/app-icon.png').content.startswith(b'\x89PNG\r\n\x1a\n')
        assert c.get('/static/planner.js').status_code==200
        assert '/api/copilot/launcher.js' in c.get('/').text
        launcher=c.get('/api/copilot/launcher.js')
        assert launcher.status_code==200 and 'Faustus' in launcher.text
    with TestClient(app) as c:
        assert len(c.get('/api/records').json())==2


@pytest.mark.anyio
async def test_real_mcp_stdio(tmp_path):
    import os,sys
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    env={**os.environ,'DANTZIG_DATA':str(tmp_path/'mcp')}
    params=StdioServerParameters(command=sys.executable,args=['-m','dantzig.mcp_server'],env=env)
    async with stdio_client(params) as (read,write):
        async with ClientSession(read,write) as session:
            await session.initialize()
            tools=await session.list_tools()
            assert {"dantzig_validate","dantzig_example","dantzig_save_problem","dantzig_solve","dantzig_records","dantzig_record"} <= {t.name for t in tools.tools}
            assert not (tmp_path/'mcp').exists()
            r=await session.call_tool('dantzig_solve',{'problem':example(),'seconds':5})
            assert not r.is_error
            # Text is the interoperable fallback, structuredContent may add a result envelope.
            data=json.loads(next(x.text for x in r.content if x.type=='text'))
            assert data['result']['status']=='optimal'
            assert data['result']['weighted_tardiness']==4
            loaded=await session.call_tool('dantzig_record',{'record_id':data['id']})
            assert not loaded.is_error
            exported=await session.call_tool('dantzig_export',{'document':data,'kind':'results'})
            assert not exported.is_error
            export_data=json.loads(next(x.text for x in exported.content if x.type=='text'))
            assert export_data['url'].endswith(export_data['id'])
            kept=await session.call_tool('dantzig_record',{'record_id':export_data['id']})
            assert json.loads(next(x.text for x in kept.content if x.type=='text'))['document']==data


def test_http_export_exact_and_durable(tmp_path,monkeypatch):
    monkeypatch.setenv('DANTZIG_DATA',str(tmp_path))
    with TestClient(app) as c:
        original={'name':'Borrador Ω 李明','jobs':[], 'integer':9007199254740993}
        export=c.post('/api/exports',json={'document':original}).json()
        downloaded=c.get(export['url'])
        assert downloaded.status_code==200 and downloaded.json()==original
        assert 'attachment' in downloaded.headers['content-disposition']
        assert export['filename'] in downloaded.headers['content-disposition']
        other=c.post('/api/problems',json=example()).json()
        assert c.get('/api/exports/'+other['id']).status_code==404
        assert c.get('/api/exports/missing').status_code==404
        assert c.post('/api/exports',json={'document':{},'kind':'other'}).status_code==422
    with TestClient(app) as c:
        assert c.get(export['url']).json()==original


@pytest.fixture
def anyio_backend():return 'asyncio'


def test_solve_keeps_fixed_work_when_replanning_after_a_closure():
    raw = {
        "name": "Fictional workshop",
        "resources": ["Bench A", "Bench B"],
        "jobs": [
            {"id": "committed", "durations": {"Bench A": 1, "Bench B": 4},
             "fixed_resource": "Bench B", "fixed_start": 100},
            {"id": "waiting", "durations": {"Bench B": 2}, "after": ["committed"]},
        ],
        "unavailability": {"Bench B": [{"start": 104, "end": 108}]},
    }
    problem = Problem.model_validate(raw)
    result = solve(problem)
    assert result["status"] == "optimal"
    assert result["verified"]
    assert result["schedule"] == [
        {"job": "committed", "resource": "Bench B", "start": 100, "end": 104},
        {"job": "waiting", "resource": "Bench B", "start": 108, "end": 110},
    ]

    raw["unavailability"]["Bench B"][0]["start"] = 103
    assert solve(Problem.model_validate(raw))["status"] == "infeasible"


def test_comparison_reopens_two_calculations_with_job_differences(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    problem = {"name": "Invented", "resources": ["Bench"],
               "jobs": [{"id": "frame", "due": 2, "durations": {"Bench": 2}}]}
    with TestClient(app) as client:
        base = client.post("/api/solve", json={"problem": problem}).json()
        problem["jobs"][0]["release"] = 4
        variant = client.post("/api/solve", json={"problem": problem}).json()
        saved = client.post("/api/comparisons", json={"base_id": base["id"], "variant_id": variant["id"]}).json()
        record = client.get("/api/records/" + saved["id"]).json()
        assert record["kind"] == "comparison"
        assert record["base_id"] == base["id"] and record["variant_id"] == variant["id"]
        change, = record["changes"]
        assert change["job"] == "frame"
        assert change["base"]["end"] == 2 and change["variant"]["end"] == 6
        assert change["base"]["tardiness"] == 0 and change["variant"]["tardiness"] == 4


def test_saved_calculation_tables_download_as_csv(tmp_path, monkeypatch):
    import csv

    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    with TestClient(app) as client:
        run = client.post("/api/solve", json={"problem": example()}).json()
        schedule = client.get("/api/records/" + run["id"] + "/table.csv")
        assert schedule.headers["content-disposition"] == 'attachment; filename="schedule.csv"'
        rows = list(csv.DictReader(schedule.content.decode("utf-8-sig").splitlines()))
        assert {row["job"] for row in rows} == {row["job"] for row in run["result"]["schedule"]}
        materials = client.post("/api/configurator/complete", json={"catalog_id": "batch-kit", "save": True}).json()
        table = client.get("/api/records/" + materials["record_id"] + "/table.csv")
        assert table.headers["content-disposition"] == 'attachment; filename="materials.csv"'
        rows = list(csv.DictReader(table.content.decode("utf-8-sig").splitlines()))
        assert [(row["qty"], row["total"]) for row in rows] == [("3", "285"), ("6", "10")]


def test_order_csv_import_becomes_a_solvable_problem(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    sheet = (
        "\ufeffPedido;Recurso;Duraci\u00f3n;Entrega;Despu\u00e9s\n"
        "A;Bench 1;8;12;\n"
        "A;Bench 2;5;;\n"
        "B;Bench 1;3;15;A\n"
    )
    with TestClient(app) as client:
        imported = client.post("/api/orders/import", json={"text": sheet, "name": "Invented order sheet"})
        imported.raise_for_status()
        problem = imported.json()
        assert problem["jobs"][0]["durations"] == {"Bench 1": 8, "Bench 2": 5}
        produced = client.post("/api/solve", json={"problem": problem}).json()["result"]["schedule"]
        assert produced[0]["resource"] == "Bench 2"
        assert produced[1]["start"] >= produced[0]["end"]


def test_filter_saved_document_names_without_accents(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    with TestClient(app) as client:
        saved = client.post("/api/problems", json={**example(), "name": "Montaje rápido"}).json()
        client.post("/api/problems", json={**example(), "name": "Montaje largo"})
        results = client.get("/api/records", params={"kind": "problem", "query": "RAPIDO montaje"}).json()
        assert [item["uri"] for item in results] == [saved["uri"]]


def test_configuration_preparation_draft_keeps_quantities_and_source(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    with TestClient(app) as client:
        configured = client.post("/api/configurator/complete", json={"catalog_id": "batch-kit", "save": True}).json()
        response = client.get("/api/records/" + configured["record_id"] + "/preparation", params={"resource": "Bench"})
        response.raise_for_status()
        draft = response.json()
        assert draft["source_uri"] == configured["uri"]
        assert [job["id"].split(" \u00d7 ")[-1] for job in draft["jobs"]] == ["3", "6"]
        assert all(not job["durations"] for job in draft["jobs"])
        for job in draft["jobs"]:
            job["durations"]["Bench"] = 4
        plan = client.post("/api/solve", json={"problem": draft}).json()
        assert plan["result"]["status"] == "optimal"
        assert plan["result"]["makespan"] == 8


def test_saved_configuration_lot_keeps_batch_and_per_unit_materials(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    with TestClient(app) as client:
        configured = client.post("/api/configurator/complete", json={"catalog_id": "batch-kit", "save": True}).json()
        response = client.post(f"/api/records/{configured['record_id']}/preparation/lot",
                               json={"requested_by": "2027-02-01", "resource": "Bench"})
        response.raise_for_status()
        result = response.json()
        saved = client.get("/api/records/" + result["id"]).json()
        assert saved["lot"]["quantity"] == 3 and saved["lot"]["requested_by"] == "2027-02-01"
        assert [line["quantity"] for line in saved["lot"]["parts"]] == [1, 2]
        assert saved["lot"]["plan"]["uri"] == saved["uri"]
        assert saved["lot"]["origin"]["uri"] == configured["uri"]
        assert saved["resources"] == ["Bench"] and all(not job["durations"] for job in saved["jobs"])
        repeat = client.post(f"/api/records/{saved['id']}/lot/repeat", json={"quantity": 4}).json()
        assert [line["quantity"] * repeat["lot"]["quantity"] for line in repeat["lot"]["parts"]] == [4, 8]


def test_plan_summary_counts_available_time_and_late_deliveries(tmp_path, monkeypatch):
    from dantzig import service

    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    problem = {
        "name": "Fictional capacity",
        "resources": ["Bench 1", "Bench 2"],
        "jobs": [
            {"id": "A", "durations": {"Bench 1": 4}, "fixed_start": 6, "due": 8},
            {"id": "B", "durations": {"Bench 2": 2}, "fixed_start": 0, "due": 2},
        ],
        "unavailability": {"Bench 1": [{"start": 0, "end": 2}, {"start": 1, "end": 4}, {"start": 12, "end": 20}],
                           "Bench 2": [{"start": 3, "end": 20}]},
    }
    run = service.solve_problem(problem)
    expected = {"due": 2, "on_time": 1,
                "late": [{"job": "A", "resource": "Bench 1", "due": 8, "end": 10, "delay": 2}],
                "resources": [{"resource": "Bench 1", "work": 4, "available": 6, "unavailable": 4},
                              {"resource": "Bench 2", "work": 2, "available": 3, "unavailable": 7}]}
    assert run["result"].pop("summary") == expected
    legacy = service.save("run", {"name": run["name"], "problem": run["problem"], "result": run["result"]})
    assert service.load(legacy["id"])["result"]["summary"] == expected


def test_replan_from_cutoff_keeps_work_in_progress(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    problem = {"name": "Fictional shift", "resources": ["Bench"], "jobs": [
        {"id": "A", "durations": {"Bench": 6}},
        {"id": "B", "durations": {"Bench": 4}, "after": ["A"]},
    ]}
    with TestClient(app) as client:
        run = client.post("/api/solve", json={"problem": problem}).json()
        response = client.get("/api/records/" + run["id"] + "/replan", params={"cutoff": 3})
        response.raise_for_status()
        prepared = response.json()
        assert prepared["fixed_jobs"] == 1 and prepared["base_id"] == run["id"]
        draft = prepared["draft"]
        assert draft["jobs"][0]["fixed_resource"] == "Bench"
        assert draft["jobs"][0]["fixed_start"] == 0
        assert draft["jobs"][1]["release"] == 3
        draft["unavailability"] = {"Bench": [{"start": 6, "end": 8}]}
        result = client.post("/api/solve", json={"problem": draft}).json()["result"]
        assert [row["start"] for row in result["schedule"]] == [0, 8]
        original = client.get("/api/records/" + run["id"]).json()
        assert original["problem"]["jobs"][0]["fixed_start"] is None


def test_deadline_variant_keeps_other_constraints_and_the_original(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    problem = {
        "name": "Fictional backlog", "resources": ["Bench"],
        "jobs": [{"id": "A", "durations": {"Bench": 5}, "deadline": 3}],
        "unavailability": {"Bench": [{"start": 0, "end": 4}]},
    }
    with TestClient(app) as client:
        original = client.post("/api/solve", json={"problem": problem}).json()
        assert original["result"]["status"] == "infeasible"
        original_url = "/api/records/" + original["id"]
        response = client.post(original_url + "/deadline-variant")
        response.raise_for_status()
        variant = response.json()
        assert variant["result"]["schedule"] == [{"job": "A", "resource": "Bench", "start": 4, "end": 9}]
        assert variant["deadline_review"] == {
            "original_uri": original["uri"],
            "exceeded": [{"job": "A", "deadline": 3, "end": 9, "delay": 6}],
        }
        assert client.get(original_url).json()["problem"]["jobs"][0]["deadline"] == 3
        assert client.get("/api/records/" + variant["id"]).json()["deadline_review"] == variant["deadline_review"]


def test_duplicate_jobs_shifts_times_and_remaps_only_the_selected_dependencies(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    draft = {
        "name": "Fictional repeat", "unit": "min", "resources": ["Bench"],
        "jobs": [
            {"id": "Setup", "durations": {"Bench": 1}},
            {"id": "Cut", "durations": {"Bench": 2}, "release": 1, "fixed_start": 2, "after": ["Setup"]},
            {"id": "Pack", "durations": {"Bench": 1}, "due": 6, "deadline": 8, "after": ["Cut", "Setup"]},
        ],
        "unavailability": {"Bench": [{"start": 8, "end": 10}]},
    }
    with TestClient(app) as client:
        response = client.post("/api/orders/duplicate", json={"draft": draft, "job_ids": ["Cut", "Pack"], "offset": 10})
        response.raise_for_status()
        result = response.json()
        assert result["added"] == ["Cut (2)", "Pack (2)"]
        updated = result["draft"]
        assert updated["jobs"][:3] == draft["jobs"]
        cut, pack = updated["jobs"][3:]
        assert (cut["release"], cut["fixed_start"], cut["after"]) == (11, 12, ["Setup"])
        assert (pack["release"], pack["due"], pack["deadline"], pack["after"]) == (10, 16, 18, ["Cut (2)", "Setup"])
        assert updated["unavailability"] == draft["unavailability"]
        assert client.post("/api/solve", json={"problem": updated}).json()["result"]["status"] == "optimal"


def test_lot_comparison_delays_only_material_shortages_and_respects_capacity(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    problem = {
        "name": "Fictional bench lot", "resources": ["Bench"],
        "jobs": [{"id": "Frame", "material_line": "frame", "durations": {"Bench": 2}, "due": 5},
                 {"id": "Pack", "durations": {"Bench": 1}, "after": ["Frame"]}],
        "unavailability": {"Bench": [{"start": 4, "end": 7}]},
        "lot": {"quantity": 3, "parts": [{"line_id": "frame", "quantity": 2, "unit": "unit",
                                         "part_ref": {"uri": "hoard://shannon/design/fixture", "revision": "2"}}]},
    }
    with TestClient(app) as client:
        response = client.post("/api/lots/compare", json={
            "problem": problem, "available": {"frame": 4}, "available_at": 4,
        })
        response.raise_for_status()
        result = response.json()
        assert result["lot_review"]["finish_delta"] == 7
        assert result["lot_review"]["tardiness_delta"] == 4
        affected, = result["lot_review"]["affected"]
        assert (affected["job"], affected["missing"]) == ("Frame", 2)
        variant = client.get("/api/records/" + result["variant_id"]).json()
        assert variant["result"]["schedule"][0]["start"] == 7


def test_lot_comparison_keeps_individual_arrivals_and_reproducible_inputs(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    parts = [{"line_id": name, "part_ref": {"uri": f"hoard://shannon/design/{name}", "revision": "1"},
              "quantity": 2, "unit": "unit"} for name in ("frame", "cover")]
    problem = {"name": "Fixture", "resources": ["Bench"], "lot": {"quantity": 1, "parts": parts},
               "jobs": [{"id": name, "material_line": name, "durations": {"Bench": 2}, "due": 4}
                        for name in ("frame", "cover")]}
    assumptions = {"available": {"frame": 1, "cover": 0.5}, "available_at": 3, "arrival_by_line": {"cover": 8}}
    with TestClient(app) as client:
        response = client.post("/api/lots/compare", json={"problem": problem, **assumptions})
        response.raise_for_status()
        comparison = response.json()
        review = comparison["lot_review"]
        assert {field: review[field] for field in assumptions} == assumptions
        assert {line["line_id"]: line["available_at"] for line in review["shortages"]} == {"frame": 3, "cover": 8}
        variant = client.get("/api/records/" + comparison["variant_id"]).json()
        assert {row["job"]: row["start"] for row in variant["result"]["schedule"]} == {"frame": 3, "cover": 8}
        baseline = client.get("/api/records/" + comparison["base_id"]).json()
        reopened = client.post("/api/lots/compare", json={"problem": baseline["problem"], **assumptions}).json()
        assert reopened["lot_review"] == review


def test_lot_readiness_reports_direct_and_inherited_material_shortages(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    part = {"line_id": "frame", "part_ref": {"uri": "hoard://shannon/design/fixture", "revision": "1"},
            "quantity": 2, "unit": "unit"}
    problem = {"name": "Fixture", "resources": ["Bench"], "lot": {"quantity": 1, "parts": [part]},
               "jobs": [{"id": name, "durations": {}, **fields} for name, fields in [
                   ("pack", {"after": ["assemble"]}), ("cut", {"material_line": "frame"}),
                   ("inspect", {}), ("assemble", {"after": ["cut"]}),
               ]]}
    with TestClient(app) as client:
        response = client.post("/api/lots/readiness", json={"problem": problem, "available": {"frame": 1}})
        response.raise_for_status()
        result = response.json()
        assert result["job_count"] == 4
        assert [(row["job"], [part["line_id"] for part in row["parts"]], row["waiting_for"])
                for row in result["blocked"]] == [("pack", [], ["assemble"]), ("cut", ["frame"], []),
                                                 ("assemble", [], ["cut"])]
        assert client.post("/api/lots/readiness", json={"problem": problem, "available": {"frame": 2}}).json()["blocked"] == []


def test_lot_calendar_applies_the_requested_date_to_terminal_orders(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    part = {"line_id": "frame", "part_ref": {"uri": "hoard://shannon/design/fixture", "revision": "1"},
            "quantity": 2, "unit": "unit"}
    problem = {"name": "Fixture", "unit": "h", "resources": ["Bench"],
               "lot": {"quantity": 1, "parts": [part], "requested_by": "2027-01-15"},
               "jobs": [{"id": "Frame", "material_line": "frame", "durations": {"Bench": 2}, "due": 10},
                        {"id": "Pack", "after": ["Frame"], "durations": {"Bench": 1}}]}
    assumptions = {"problem": problem, "available": {"frame": 1}, "available_at": 3,
                   "planning_start": "2027-01-15T20:00"}
    with TestClient(app) as client:
        response = client.post("/api/lots/compare", json=assumptions)
        response.raise_for_status()
        comparison = response.json()
        review = comparison["lot_review"]
        assert review["calendar"] == {"requested_by": "2027-01-15", "derived_due_jobs": ["Pack"],
                                      "base_finish": "2027-01-15T23:00:00", "variant_finish": "2027-01-16T02:00:00"}
        assert review["tardiness_delta"] == 2
        run = client.get("/api/records/" + comparison["variant_id"]).json()
        assert {job["id"]: job["due"] for job in run["problem"]["jobs"]} == {"Frame": 10, "Pack": 4}


def test_available_material_scenario_schedules_only_covered_orders(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    part = {"line_id": "frame", "part_ref": {"uri": "hoard://shannon/design/fixture", "revision": "1"},
            "quantity": 2, "unit": "unit"}
    problem = {"name": "Fixture", "resources": ["Bench"], "lot": {"quantity": 1, "parts": [part]},
               "unavailability": {"Bench": [{"start": 0, "end": 2}]},
               "jobs": [{"id": name, "durations": {"Bench": 1}, **fields} for name, fields in [
                   ("cut", {"material_line": "frame"}), ("pack", {"after": ["cut"]}), ("inspect", {}),
               ]]}
    options = {"problem": problem, "available": {"frame": 1}, "only_available": True, "available_at": 12}
    with TestClient(app) as client:
        response = client.post("/api/lots/compare", json=options)
        response.raise_for_status()
        result = response.json()
        review = result["lot_review"]
        assert review["only_available"]
        assert review["finish_delta"] is review["tardiness_delta"] is None
        assert [(row["job"], row["waiting_for"]) for row in review["deferred"]] == [("cut", []), ("pack", ["cut"])]
        run = client.get("/api/records/" + result["variant_id"]).json()
        assert [(row["job"], row["start"]) for row in run["result"]["schedule"]] == [("inspect", 2)]
        problem["jobs"].pop()
        blocked = client.post("/api/lots/compare", json=options).json()
        assert blocked == {"status": "blocked", "deferred": review["deferred"]}


def test_lot_job_waits_for_all_its_required_parts_and_capacity(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    parts = [{"line_id": name, "part_ref": {"uri": f"hoard://shannon/design/{name}", "revision": "1"},
              "quantity": 2, "unit": "unit"} for name in ("frame", "cover")]
    problem = {"name": "Fixture", "resources": ["Bench"], "lot": {"quantity": 1, "parts": parts},
               "jobs": [{"id": "assemble", "material_line": "frame", "material_lines": ["frame", "cover"],
                         "durations": {"Bench": 2}}],
               "unavailability": {"Bench": [{"start": 7, "end": 10}]}}
    with TestClient(app) as client:
        response = client.post("/api/lots/compare", json={
            "problem": problem, "available": {"frame": 1, "cover": 0.5},
            "available_at": 3, "arrival_by_line": {"cover": 8},
        })
        response.raise_for_status()
        saved = response.json()
        assert [(row["job"], row["line_id"]) for row in saved["lot_review"]["affected"]] == [
            ("assemble", "frame"), ("assemble", "cover"),
        ]
        run = client.get("/api/records/" + saved["variant_id"]).json()
        assert run["problem"]["jobs"][0]["release"] == 8
        assert run["result"]["schedule"][0]["start"] == 10
