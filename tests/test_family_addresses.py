"""A saved plan's family address: the manifest patterns checked by the Hub's own resolver, the page routes that open
a record or a catalog by id, and "Related across the family" asking a minimal, scoped question. The memory is a fake."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dantzig import family_related, service
from dantzig.app import app
from dantzig.hoard_link import fam_related

ROOT = Path(__file__).resolve().parent.parent
HUB = Path(os.environ.get("HOARD_HUB_DIR") or ROOT.parent / "Hoard Hub")
STATIC = ROOT / "dantzig" / "static"
UUID = "0b0e7c1e-5a52-4f4e-9c39-0d6c1d1f2a77"

# (uri, locator, path expected under the app's address)
CASES = [
    (f"hoard://dantzig/plan/{UUID}", None, f"/#/record/{UUID}"),
    (f"hoard://dantzig/plan/{UUID}", "material:Panel A/2#B", f"/#/record/{UUID}?material=Panel%20A%2F2%23B"),
    (f"hoard://dantzig/plan/{UUID}", "job:Bench A/#2", f"/#/record/{UUID}?job=Bench%20A%2F%232"),
    (f"hoard://dantzig/run/{UUID}", None, f"/#/record/{UUID}"),
    (f"hoard://dantzig/run/{UUID}", "job:Bench A/#2", f"/#/record/{UUID}?job=Bench%20A%2F%232"),
    (f"hoard://dantzig/run/{UUID}", "job:3 · Bench A/#2", f"/#/record/{UUID}?job=3%20%C2%B7%20Bench%20A%2F%232"),
    (f"hoard://dantzig/catalog/{UUID}", None, f"/configurator#/catalog/{UUID}"),
    (f"hoard://dantzig/configuration/{UUID}", None, f"/configurator#/run/{UUID}"),
    (f"hoard://dantzig/configuration/{UUID}/part/2", None, f"/configurator#/run/{UUID}?part=2"),
    (f"hoard://dantzig/comparison/{UUID}", None, f"/#/record/{UUID}"),
    (f"hoard://dantzig/export/{UUID}", None, f"/#/export/{UUID}"),
]
NOT_LINKED = ["hoard://dantzig/plan/a/b", "hoard://dantzig/unknown/c1"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    with TestClient(app) as c:
        yield c

def test_saved_references_keep_a_locator_and_can_be_removed(client):
    record = client.post("/api/problems", json=service.example()).json()
    path = f"/api/records/{record['id']}/references"
    address = "hoard://links/book/42#page%3A7"

    assert client.get(path).json() == []
    for title in ("Draft manual", "Workshop manual"):
        assert client.post(path, json={"address": address, "title": title}).status_code == 200
    assert client.get(path).json() == [{"address": address, "title": "Workshop manual"}]
    assert client.delete(path, params={"address": address}).json() == {"removed": True}
    assert client.get(path).json() == []


RESOLVER = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from hoard_link.hub.open_uri import declared_patterns, resolve
data = json.loads(sys.stdin.read())
family = data["manifest"].get("x-family") or {}
patterns, errors = declared_patterns(family)
apps = [{"id": data["manifest"]["id"], "name": data["manifest"]["name"], "url": "http://app.test", "state": "running",
         "launchable": True, "family": family}]
print(json.dumps({"patterns": len(patterns), "errors": errors,
                  "results": [resolve(c[0], c[1], apps) for c in data["cases"]]}))
"""


def _manifest() -> dict:
    return json.loads((ROOT / "faustus-plugin.json").read_text(encoding="utf-8"))


def _hub_resolve(tmp_path: Path, cases: list) -> dict:
    python = next((HUB / rel for rel in (".venv/Scripts/python.exe", ".venv/bin/python", "venv/Scripts/python.exe",
                                         "venv/bin/python") if (HUB / rel).is_file()), None)
    if python is None or not (HUB / "hoard_link" / "hub" / "open_uri.py").is_file():
        pytest.skip("the Hub repository (with its venv) is not next to this one; set HOARD_HUB_DIR")
    script = tmp_path / "resolve_with_hub.py"
    script.write_text(RESOLVER, encoding="utf-8")
    out = subprocess.run([str(python), str(script), str(HUB)], input=json.dumps({"manifest": _manifest(), "cases": cases}),
                         capture_output=True, text=True, timeout=120, cwd=str(tmp_path))
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def hit(uri, title, scope=None):
    return {"uri": uri, "title": title, "kind": uri.split("/")[3], "by_app": uri.split("/")[2], "snippet": "An invented passage",
            "scope": scope or {"sphere": "personal", "project": None, "world": None}, "score": 0.5, "source": {}}


@pytest.fixture
def memory(monkeypatch):
    """Replaces the central memory: records each recall and answers invented hits."""
    calls = []
    hits = [hit("hoard://links/link/l1", "Minutes about the invented workshop plan"),
            hit("hoard://dantzig/plan/other", "Another project of this app"),
            hit("hoard://talos/minutes/m1", "Work meeting", scope={"sphere": "work"})]

    def recall(query, scope=None, **kw):
        calls.append({"query": query, "scope": scope, **kw})
        return {"ok": True, "result": {"hits": hits}}

    monkeypatch.setattr(fam_related._know, "recall", recall)
    monkeypatch.setattr(fam_related, "_apps", lambda timeout: {"links": {"name": "Links Hoard", "url": "http://127.0.0.1:9"}})
    fam_related.forget()
    yield calls
    fam_related.forget()


def test_open_patterns_are_valid_for_the_hub(tmp_path):
    declared = _manifest()["x-family"]["open"]
    answer = _hub_resolve(tmp_path, [])
    assert answer["errors"] == [] and answer["patterns"] == len(declared)
    assert [entry["path"] for entry in declared if not entry.get("locator")][:2] == [family_related.OPEN_PATH] * 2


def test_each_uri_opens_the_exact_page(tmp_path):
    answer = _hub_resolve(tmp_path, [[u, loc] for u, loc, _ in CASES] + [[u, None] for u in NOT_LINKED])
    results = answer["results"]
    for (uri, locator, path), res in zip(CASES, results):
        assert res["ok"] and res["exact"], (uri, res)
        assert res["url"] == "http://app.test" + path, (uri, locator, res["url"])
        assert res["locator_used"] == bool(locator)
    for uri, res in zip(NOT_LINKED, results[len(CASES):]):
        assert res["exact"] is False and res["url"] == "http://app.test/", uri


def test_the_routes_exist_in_the_interface(client):
    for url, module in (("/", "planner.js"), ("/configurator", "configurator.js")):
        page = client.get(url)
        assert page.status_code == 200 and '<hoard-related id="related"' in page.text
        assert f'<script type="module" src="/static/{module}"></script>' in page.text
        assert client.get(f"/static/{module}").status_code == 200
    family_ui = client.get("/static/family-ui.js").text
    for script_url in ("/api/family/related.js", "/api/family/uri-links.js"):
        assert script_url in family_ui
        assert client.get(script_url).status_code == 200
    assert "customElements.define" in client.get("/api/family/related.js").text
    saved = client.post("/api/problems", json=service.example()).json()
    assert family_related.ID_RE.match(saved["id"])                                  # what the route's pattern accepts
    assert client.get(f"/api/records/{saved['id']}").json()["kind"] == "problem"
    exported = client.post("/api/exports", json={"document": service.example(), "kind": "problem"}).json()
    assert exported["url"] == f"/api/exports/{exported['id']}" and client.get(exported["url"]).status_code == 200


def test_related_asks_the_saved_plan_name_in_the_server_scope(client, memory):
    problem = {**service.example(), "name": "Invented workshop plan"}
    saved = client.post("/api/problems", json=problem).json()
    uri = family_related.record_uri({"id": saved["id"], "kind": "problem"})
    assert uri == f"hoard://dantzig/plan/{saved['id']}"
    r = client.get("/api/family/related", params={"uri": uri, "title": "Page title ignored", "scope": "work",
                                                  "text": "secret words from the page"})
    body = r.json()
    assert r.status_code == 200 and body["ok"] is True and r.headers["cache-control"] == "no-store"
    [asked] = memory
    assert asked["query"] == "Invented workshop plan"
    expected = ["hoard://links/link/l1"]
    if hasattr(fam_related, "ALL_SCOPE"):
        assert asked["options"] == {"scope_mode": "all"} and asked["scope"] is None
        expected.append("hoard://talos/minutes/m1")
        assert body["items"][-1]["scope"]["sphere"] == "work"
    else:
        assert asked["scope"] == {"sphere": "personal"}
    assert [item["uri"] for item in body["items"]] == expected


def test_a_draft_an_unknown_record_or_another_kind_asks_nothing(client, memory):
    saved = client.post("/api/problems", json=service.example()).json()
    for uri in ("hoard://dantzig/plan/nope", f"hoard://dantzig/run/{saved['id']}", f"hoard://dantzig/catalog/{saved['id']}",
                "hoard://dantzig/plan/..%2Fx", "hoard://links/link/l1", ""):
        body = client.get("/api/family/related", params={"uri": uri, "title": "A page title", "text": "page text"}).json()
        assert body["reason"] == "no_query" and body["items"] == [], uri
    assert memory == []

def test_publish_and_read_exact_saved_address(client, monkeypatch):
    from dantzig import knowledge

    saved = client.post("/api/problems", json={**service.example(), "name": "Invented workshop"}).json()
    cards = {}

    def remember(item, *, idempotency_key, timeout_s):
        assert idempotency_key == "dantzig:record:" + saved["id"]
        assert item["scope"] == {"sphere": "personal"}
        assert "jobs" not in item
        cards[item["uri"]] = item
        return {"ok": True}

    def get(uri, *, scope, timeout_s):
        return {"ok": True, "result": {"items": [cards[uri]] if uri in cards else []}}

    monkeypatch.setattr(knowledge.fam_know, "remember", remember)
    monkeypatch.setattr(knowledge.fam_know, "get", get)
    path = "/api/records/" + saved["id"] + "/memory"
    assert client.get(path).json() == {"ok": True, "title": None, "cached": False}
    assert client.post(path).json()["uri"] == saved["uri"]
    assert client.get(path).json()["title"] == "Invented workshop"


def test_project_draft_and_reference_round_trip(client, monkeypatch):
    from dantzig import atlas

    calls = []

    def call(app, tool, args, *, timeout):
        assert app == "atlas"
        calls.append((tool, args))
        return {"ok": True, "result": {"ok": True, "project": {"id": "p1", "name": "Invented project"}}}

    monkeypatch.setattr(atlas.family, "call", call)
    draft = client.get("/api/atlas/projects/p1/draft").json()["draft"]
    problem = {**service.example(), "name": draft["name"], "source_uri": draft["source_uri"]}
    saved = client.post("/api/problems", json=problem).json()
    answer = client.post("/api/records/" + saved["id"] + "/project").json()
    assert answer == {"ok": True, "uri": "hoard://atlas/project/p1"}
    assert calls == [
        ("atlas_project", {"project_id": "p1"}),
        ("atlas_family_reference_save", {"project_id": "p1", "uri": saved["uri"], "title": "Invented project"}),
    ]
    new = client.post("/api/problems", json=service.example()).json()
    assert client.post("/api/records/" + new["id"] + "/project").json()["ok"]
    assert calls[-2][0] == "atlas_project_create"
    assert calls[-2][1]["request_id"] == "dantzig:record:" + new["id"]


def test_atlas_csv_import_keeps_file_and_project_reference(client, monkeypatch, tmp_path):
    from dantzig import atlas

    path = tmp_path / "orders.csv"
    path.write_text("job,resource,duration\nA,Bench,6\n", encoding="utf-8")
    links = []

    def call(app, tool, args, *, timeout):
        if tool == "atlas_file_resolve":
            assert args == {"file_id": "f1"}
            data = {"file": {"id": "f1", "project_id": "p1", "path": str(path),
                             "title": "Invented orders", "exists": True}}
        else:
            assert tool == "atlas_family_reference_save"
            links.append(args)
            data = {}
        return {"ok": True, "result": {"ok": True, **data}}

    monkeypatch.setattr(atlas.family, "call", call)
    draft = client.get("/api/atlas/files/f1/draft").json()["draft"]
    assert draft["source_uri"] == "hoard://atlas/file/f1"
    assert draft["jobs"][0]["durations"] == {"Bench": 6}
    saved = client.post("/api/problems", json=draft).json()
    assert client.post("/api/records/" + saved["id"] + "/project").json()["uri"] == "hoard://atlas/project/p1"
    assert links == [{"project_id": "p1", "uri": saved["uri"], "title": "Invented orders"}]


def test_save_dated_variant_calendar_in_original_atlas_project(client, monkeypatch, tmp_path):
    destination = tmp_path / "atlas"
    destination.mkdir()
    registered = []

    def call(app, tool, args, *, timeout):
        assert app == "atlas" and args["project_id"] == "p1"
        if tool == "atlas_location":
            data = {"path": str(destination), "relative_path": "hoards/dantzig"}
        elif tool == "atlas_file_register":
            registered.append(args)
            data = {"file": {"id": "material-calendar"}}
        else:
            assert tool == "atlas_family_reference_save"
            data = {}
        return {"ok": True, "result": {"ok": True, **data}}

    monkeypatch.setattr("dantzig.atlas.family.call", call)
    part = {"line_id": "frame", "part_ref": {"uri": "hoard://shannon/design/fixture", "revision": "1"},
            "quantity": 2, "unit": "unit"}
    inspection = "Check; inspection, " + "dimension " * 9
    problem = {"name": "Fixture", "unit": "h", "resources": ["Bench"],
               "lot": {"quantity": 1, "parts": [part], "project": {"uri": "hoard://atlas/project/p1", "revision": "1"}},
               "unavailability": {"Bench": [{"start": 0, "end": 1}]},
               "jobs": [{"id": "Frame", "material_line": "frame", "durations": {"Bench": 1}},
                        {"id": inspection, "durations": {"Bench": 2}}]}
    result = client.post("/api/lots/compare", json={
        "problem": problem, "available": {"frame": 1}, "only_available": True, "planning_start": "2027-01-15T08:00",
    })
    result.raise_for_status()
    path = "/api/records/" + result.json()["id"]
    download = client.get(path + "/calendar.ics")
    download.raise_for_status()
    assert download.headers["content-type"].startswith("text/calendar")
    lines = download.content.split(b"\r\n")
    assert max(map(len, lines)) <= 75 and lines.count(b"BEGIN:VEVENT") == 1
    assert b"DTSTART:20270115T090000" in lines and b"DTEND:20270115T110000" in lines
    assert b"LOCATION:Bench" in lines
    assert "SUMMARY:Check\\; inspection\\, " + "dimension " * 9 in download.text.replace("\r\n ", "")
    uploaded = {"ok": True, "uri": "hoard://atlas/file/material-calendar", "project_uri": "hoard://atlas/project/p1"}
    assert client.post(path + "/project/calendar").json() == uploaded
    assert client.post(path + "/project/calendar").json() == uploaded
    assert registered[0]["relative_path"] == registered[1]["relative_path"]
    calendar, = destination.glob("*.ics")
    assert calendar.read_bytes() == download.content


def test_export_material_comparison_to_its_original_atlas_project(client, monkeypatch, tmp_path):
    import csv
    from pathlib import PurePosixPath

    destination = tmp_path / "atlas"
    destination.mkdir()
    registered = []

    def call(app, tool, args, *, timeout):
        assert app == "atlas" and args["project_id"] == "p1"
        if tool == "atlas_location":
            data = {"path": str(destination), "relative_path": "hoards/dantzig"}
        elif tool == "atlas_file_register":
            registered.append(args)
            data = {"file": {"id": "material-report"}}
        else:
            assert tool == "atlas_family_reference_save"
            data = {}
        return {"ok": True, "result": {"ok": True, **data}}

    monkeypatch.setattr("dantzig.atlas.family.call", call)
    part = {"line_id": "frame", "part_ref": {"uri": "hoard://shannon/design/fixture", "locator": "part:frame",
                                            "revision": "2"}, "quantity": 2, "unit": "unit"}
    problem = {"name": "Fixture", "resources": ["Bench"],
               "lot": {"quantity": 1, "parts": [part], "project": {"uri": "hoard://atlas/project/p1", "revision": "1"}},
               "jobs": [{"id": name, "durations": {"Bench": 1}, **fields} for name, fields in [
                   ("cut", {"material_line": "frame"}), ("pack", {"after": ["cut"]}), ("inspect", {}),
               ]]}
    comparison = client.post("/api/lots/compare", json={
        "problem": problem, "available": {"frame": 1}, "only_available": True,
    }).json()
    path = "/api/records/" + comparison["id"]
    download = client.get(path + "/table.csv")
    download.raise_for_status()
    rows = {row["job"]: row for row in csv.DictReader(download.content.decode("utf-8-sig").splitlines())}
    assert (rows["cut"]["variant_status"], rows["cut"]["missing"], rows["cut"]["part_locator"]) == ("deferred", "1.0", "part:frame")
    assert rows["cut"]["base_job_uri"].endswith("#job%3Acut")
    assert rows["pack"]["waiting_for"] == "cut"
    assert rows["inspect"]["variant_status"] == "scheduled" and rows["inspect"]["variant_job_uri"].endswith("#job%3Ainspect")
    uploaded = client.post(path + "/project/csv").json()
    assert uploaded == {"ok": True, "uri": "hoard://atlas/file/material-report", "project_uri": "hoard://atlas/project/p1"}
    assert (destination / PurePosixPath(registered[0]["relative_path"]).name).read_bytes() == download.content


def test_publish_saved_csv_to_its_project_is_repeatable(client, monkeypatch, tmp_path):
    from pathlib import PurePosixPath

    from dantzig import atlas

    destination = tmp_path / "atlas"
    destination.mkdir()
    registered = []

    def call(app, tool, args, *, timeout):
        data = {}
        if tool == "atlas_location":
            assert args == {"project_id": "p1", "area": "hoard", "app": "dantzig"}
            data = {"path": str(destination), "relative_path": "hoards/dantzig"}
        elif tool == "atlas_file_register":
            registered.append(args)
            file = destination / PurePosixPath(args["relative_path"]).name
            assert file.read_text(encoding="utf-8-sig").startswith("job,resource,start,end,unit,tardiness")
            data = {"file": {"id": f"csv{len({entry['relative_path'] for entry in registered})}"}}
        else:
            assert tool == "atlas_family_reference_save"
        return {"ok": True, "result": {"ok": True, **data}}

    monkeypatch.setattr(atlas.family, "call", call)
    problem = {**service.example(), "source_uri": "hoard://atlas/project/p1"}
    run = client.post("/api/solve", json={"problem": problem}).json()
    path = "/api/records/" + run["id"] + "/project/csv"
    first, repeated = (client.post(path).json() for _ in range(2))
    assert first == repeated == {"ok": True, "uri": "hoard://atlas/file/csv1", "project_uri": "hoard://atlas/project/p1"}
    assert registered[0] == registered[1]
    original, = destination.iterdir()
    original.write_text("Edited copy", encoding="utf-8")
    new = client.post(path).json()
    assert new["uri"] == "hoard://atlas/file/csv2"
    assert client.post(path).json() == new
    assert original.read_text(encoding="utf-8") == "Edited copy"
    assert len(list(destination.iterdir())) == 2


def test_atlas_picker_lists_project_csv_addresses_without_local_paths(client, monkeypatch):
    from dantzig import atlas

    calls = []

    def call(app, tool, args, *, timeout):
        assert app == "atlas"
        calls.append((tool, args))
        if tool == "atlas_projects":
            data = {"projects": [{"id": "p1", "name": "Fictional workshop"}]}
        else:
            assert tool == "atlas_files_search"
            data = {"has_more": True, "files": [
                {"id": "f1", "relative_path": "fixtures/cases.CSV", "title": "Motor orders"},
                {"id": "f2", "relative_path": "fixtures/cases.csv.txt", "title": "Notes"},
            ]}
        return {"ok": True, "result": {"ok": True, **data}}

    monkeypatch.setattr(atlas.family, "call", call)
    projects = client.get("/api/atlas/projects").json()
    assert projects["items"] == [{"id": "p1", "name": "Fictional workshop", "uri": "hoard://atlas/project/p1"}]
    files = client.get("/api/atlas/projects/p1/order-files", params={"query": "motor", "offset": 100}).json()
    assert files["items"] == [{"id": "f1", "name": "Motor orders", "uri": "hoard://atlas/file/f1"}]
    assert files["next_offset"] == 200
    assert calls[-1] == ("atlas_files_search", {"project_id": "p1", "query": "motor .csv",
                                               "availability": "present", "limit": 100, "offset": 100})


def test_family_search_keeps_document_locator_and_atlas_draft_action(client, monkeypatch):
    from dantzig import knowledge

    def recall(query, *, offset, granularity, limit, timeout_s):
        assert (query, offset, granularity, limit) == ("motor", 0, "document", 20)
        return {"ok": True, "result": {"has_more": True, "hits": [
            {"uri": "hoard://links/book/42", "locator": "page:7", "title": "Motor handbook"},
            {"uri": "hoard://atlas/file/f1", "title": "Orders", "meta": {"filename": "orders.CSV"}},
        ]}}

    monkeypatch.setattr(knowledge.fam_know, "recall", recall)
    result = client.get("/api/knowledge/search", params={"query": "motor"}).json()
    assert result["ok"] and result["next_offset"] == 20
    book, file = result["items"]
    assert book["uri"] == "hoard://links/book/42" and book["locator"] == "page:7"
    assert file["draft_file"] == "f1"


@pytest.mark.parametrize(("kind", "reason"), [
    ("app_down", "stopped"), ("hub_down", "stopped"), ("timeout", "timeout"),
    ("not_available", "indexing"), ("tool_error", "error"),
])
def test_stopped_memory_is_told_apart_from_an_error(client, monkeypatch, kind, reason):
    from dantzig import knowledge

    saved = client.post("/api/problems", json=service.example()).json()
    for name in ("recall", "get", "remember"):
        monkeypatch.setattr(knowledge.fam_know, name, lambda *args, **options: {"ok": False, "kind": kind})
    path = "/api/records/" + saved["id"] + "/memory"
    assert client.get("/api/knowledge/search", params={"query": "motor"}).json()["reason"] == reason
    assert client.get(path).json() == {"ok": False, "reason": reason}
    assert client.post(path).json()["reason"] == reason


def test_atlas_append_keeps_draft_and_remaps_new_precedence(client, monkeypatch, tmp_path):
    source = tmp_path / "orders.csv"
    source.write_text("job,resource,duration,after\nA,Press,3,\nA (2),Press,4,A\n", encoding="utf-8")
    monkeypatch.setattr("dantzig.atlas._call", lambda tool, args: {
        "file": {"id": "second", "exists": True, "path": str(source)},
    })
    draft = {
        "name": "Fictional backlog", "source_uri": "hoard://atlas/project/fixture", "unit": "min",
        "resources": ["Bench"], "jobs": [{"id": "A", "durations": {"Bench": 2}}],
        "unavailability": {"Bench": [{"start": 2, "end": 4}]},
    }
    response = client.post("/api/atlas/files/second/append", json=draft)
    response.raise_for_status()
    merged = response.json()["draft"]
    assert merged["resources"] == ["Bench", "Press"]
    assert [job["id"] for job in merged["jobs"]] == ["A", "A (3)", "A (2)"]
    assert merged["jobs"][2]["after"] == ["A (3)"]
    assert merged["unavailability"] == draft["unavailability"]
    assert merged["source_uri"] == draft["source_uri"]
    saved = client.post("/api/problems", json=merged)
    saved.raise_for_status()
    assert saved.json()["additional_sources"] == ["hoard://atlas/file/second"]


def test_publish_and_reopen_a_complete_problem_through_atlas(client, monkeypatch, tmp_path):
    files = {}

    def call(tool, args):
        if tool == "atlas_location":
            return {"path": str(tmp_path), "relative_path": "hoards/dantzig"}
        if tool == "atlas_file_register":
            filename = args["relative_path"].rsplit("/", 1)[-1]
            assert filename.endswith(".json")
            files["fixture-plan"] = {"id": "fixture-plan", "path": str(tmp_path / filename), "exists": True}
            return {"file": files["fixture-plan"]}
        if tool == "atlas_files_search":
            assert args["query"] == ".json"
            return {"files": list(files.values()), "has_more": False}
        if tool == "atlas_file_resolve":
            return {"file": files[args["file_id"]]}
        assert tool == "atlas_family_reference_save"
        return {}

    monkeypatch.setattr("dantzig.atlas._call", call)
    draft = {
        "name": "Fictional backlog", "source_uri": "hoard://atlas/project/fixture", "unit": "min",
        "resources": ["Bench"], "jobs": [
            {"id": "A", "durations": {"Bench": 2}},
            {"id": "B", "durations": {"Bench": 3}, "after": ["A"]},
        ],
        "recurring_unavailability": {"Bench": [{"start": 2, "end": 4, "every": 6, "repetitions": 2}]},
    }
    run = client.post("/api/solve", json={"problem": draft}).json()
    sent = client.post(f"/api/records/{run['id']}/project/problem").json()
    assert sent["uri"] == "hoard://atlas/file/fixture-plan"
    found = client.get("/api/atlas/projects/fixture/order-files", params={"file_format": "json"}).json()
    assert found["items"][0]["uri"] == sent["uri"]
    reopened = client.get("/api/atlas/files/fixture-plan/draft").json()["draft"]
    assert reopened == {**run["problem"], "source_uri": sent["uri"], "additional_sources": [draft["source_uri"]]}


def test_received_parts_persist_one_native_editable_plan(client):
    source = {"uri": "hoard://shannon/design/demo", "locator": "part:frame", "revision": "2"}
    request = {
        "v": 1, "request_id": "fictional-intake-1", "flow_id": "fictional-lot",
        "origin": source, "scope": {"sphere": "work", "project": "demo"},
        "project": {"uri": "hoard://atlas/project/demo", "revision": "5"},
        "payload": {"parts": [{"line_id": "frame", "part_ref": source, "quantity": 2, "unit": "unit"}],
                    "quantity": 3, "requested_by": "2027-01-15"},
    }
    received = client.post("/api/family/plan_from_parts", json=request).json()
    assert received["status"] == "done"
    assert client.post("/api/family/plan_from_parts", json=request).json() == received
    assert client.get("/api/family/deliveries/fictional-intake-1").json() == received
    key = received["result"]["uri"].rsplit("/", 1)[-1]
    saved = client.get("/api/records/" + key).json()
    assert saved["kind"] == "problem" and saved["jobs"][0]["durations"] == {}
    assert saved["lot"]["parts"][0]["part_ref"] == source
    assert saved["lot"]["quantity"] == 3 and saved["lot"]["requested_by"] == "2027-01-15"
    assert len(client.get("/api/records?kind=problem").json()) == 1


def test_configuration_lot_links_atlas_and_uses_its_reference_for_inventory(client, monkeypatch):
    linked = []

    def call(app, tool, args, *, timeout):
        data = {"ok": True}
        if tool == "atlas_project":
            assert app == "atlas" and args == {"project_id": "fixture"}
            data["project"] = {"id": "fixture", "created": 101, "sphere": "work"}
        elif tool == "atlas_family_reference_save":
            assert app == "atlas" and args["project_id"] == "fixture"
            linked.append(args["uri"])
        else:
            assert app == "homehoard" and tool == "reserve_inventory"
            assert args["project"] == {"uri": "hoard://atlas/project/fixture", "revision": "101"}
            assert args["scope"] == {"sphere": "work", "project": "fixture"}
            assert [part["quantity"] for part in args["payload"]["parts"]] == [3, 6]
            assert len({part["part_ref"]["uri"] for part in args["payload"]["parts"]}) == 2
            data = {"status": "done", "result": {"uri": "hoard://homehoard/collection/fixture", "revision": "1"}}
        return {"ok": True, "result": data}

    monkeypatch.setattr("dantzig.atlas.family.call", call)
    configuration = client.post("/api/configurator/complete", json={"catalog_id": "batch-kit", "save": True}).json()
    response = client.post(f"/api/records/{configuration['record_id']}/preparation/lot", json={"project_id": "fixture"})
    response.raise_for_status()
    lot = response.json()
    assert lot["source_uri"] == "hoard://atlas/project/fixture"
    assert lot["lot"]["origin"]["uri"] == configuration["uri"]
    assert linked == [lot["uri"]]
    booked = client.post(f"/api/records/{lot['id']}/lot/reserve",
                         json={"uri": "hoard://homehoard/room/fixture", "revision": "1"}).json()
    assert booked["result"]["uri"] == "hoard://homehoard/collection/fixture"


def test_latest_material_comparison_belongs_to_the_original_lot(client):
    part = {"uri": "hoard://shannon/design/fixture", "revision": "2"}
    delivery = client.post("/api/family/plan_from_parts", json={
        "v": 1, "request_id": "latest-intake", "flow_id": "fixture", "origin": part, "scope": {},
        "project": {"uri": "hoard://atlas/project/fixture", "revision": "1"},
        "payload": {"parts": [{"line_id": "Frame", "part_ref": part, "quantity": 2, "unit": "unit"}],
                    "quantity": 3, "requested_by": "2027-01-15"},
    }).json()
    key = delivery["result"]["uri"].rsplit("/", 1)[-1]
    path = "/api/records/" + key
    original = client.get(path).json()
    problem = {field: value for field, value in original.items() if field not in {"id", "kind", "uri"}}
    problem["jobs"][0]["durations"] = {"Preparation": 2}
    latest = path + "/lot/latest-comparison"
    assert client.get(latest).json() is None
    older, newest = (client.post("/api/lots/compare", json={
        "problem": problem, "available": {"Frame": 4}, "available_at": time,
    }).json() for time in (5, 9))
    assert older["id"] != newest["id"]
    repeated = client.post(path + "/lot/repeat", json={"quantity": 3}).json()
    repeated_problem = {field: value for field, value in repeated.items() if field not in {"id", "uri"}}
    repeated_problem["jobs"][0]["durations"] = {"Preparation": 2}
    other = client.post("/api/lots/compare", json={"problem": repeated_problem, "available": {"Frame": 6}}).json()
    assert client.get(latest).json()["uri"] == newest["uri"]
    assert client.get(f"/api/records/{repeated['id']}/lot/latest-comparison").json()["uri"] == other["uri"]


def test_recalculate_uses_source_lots_and_preserves_the_reference(client, monkeypatch):
    from dantzig import workshop

    keys = ("fixture-a", "fixture-b")
    uris = [service.record_uri("problem", key) for key in keys]
    start = "2027-01-15T23:51:00"
    reference = service.save("run", {"name": "Fixture", "result": {"schedule": [], "unit": "min"},
                                     "shared_workshop": {"lots": [{"uri": uri, "shared_finish": 8 + index * 6}
                                                                  for index, uri in enumerate(uris)],
                                                         "planning_start": start}})
    seen = []

    def prepare(key, refresh):
        seen.append((key, refresh))
        problem = {"name": key, "unit": "min", "resources": ["Bench"], "objective": "makespan_then_tardiness",
                   "family_change": 0, "horizon": None, "unavailability": {}, "recurring_unavailability": {},
                   "jobs": [{"id": "Frame", "durations": {"Bench": 2}, "release": 0 if key == keys[0] else 4,
                             "due": None, "deadline": None, "fixed_start": None, "after": []}],
                   "lot": {"requested_by": None, "project": None, "quantity": 1, "parts": []}}
        return service.record_uri("problem", key), problem, [], {"lines": [], "unread": []}

    monkeypatch.setattr(workshop, "load_preparation", prepare)
    response = client.post(f"/api/records/{reference['id']}/shared-workshop/recalculate", json={})
    assert response.status_code == 200, response.json()
    review = response.json()["shared_workshop"]
    assert sorted(seen) == [(key, True) for key in keys]
    assert review["comparison"]["base_uri"] == reference["uri"] and review["planning_start"] == start
    assert [(lot["uri"], lot["reference_delta"]) for lot in review["lots"]] == [(uris[0], -6), (uris[1], -8)]
    assert service.load(reference["id"])["shared_workshop"]["lots"][1]["shared_finish"] == 14


def test_shared_workshop_reserve_uses_the_participating_lot_and_only_unreserved_amounts(client, monkeypatch):
    lot = "fixture-lot"
    run = service.save("run", {"name": "Fixture", "result": {"schedule": []},
                               "shared_workshop": {"lots": [{"uri": service.record_uri("problem", lot)}]}})
    location = {"uri": "hoard://homehoard/room/fixture", "revision": "4"}
    reply = {"status": "done", "result": {"uri": "hoard://homehoard/collection/fixture", "revision": "1"}}
    sent = []

    def reserve(key, place, only_missing):
        sent.append((key, place.model_dump(exclude_none=True), only_missing))
        return reply

    monkeypatch.setattr("dantzig.handoffs.reserve", reserve)
    path = f"/api/records/{run['id']}/shared-workshop/lots/{lot}/reserve"
    assert client.post(path, json=location).json() == reply
    assert sent == [(lot, location, True)]


def test_shared_workshop_purchases_use_the_original_lot_and_only_uncovered_amounts(client, monkeypatch):
    lot = "fixture-lot"
    run = service.save("run", {"name": "Fixture", "result": {"schedule": []},
                               "shared_workshop": {"lots": [{"uri": service.record_uri("problem", lot)}]}})
    sent = []
    reply = {"status": "done", "result": {"uri": "hoard://hermes/shipment/fixture", "revision": "1"}}

    def track(key, currency, order_ref, only_uncovered):
        sent.append((key, currency, order_ref, only_uncovered))
        return reply

    monkeypatch.setattr("dantzig.handoffs.track_purchases", track)
    path = f"/api/records/{run['id']}/shared-workshop/lots/{lot}/purchases"
    assert client.post(path, json={}).json() == reply
    assert client.post(path, json={}).json() == reply
    assert sent == [(lot, "EUR", f"workshop-{run['id']}-{lot}", True)] * 2


@pytest.mark.parametrize("cutoff", [None, 1])
def test_shared_workshop_closure_compares_finishes_against_its_saved_base(client, cutoff):
    uris = [service.record_uri("problem", "fixture-" + name.casefold()) for name in ("Cut", "Pack")]
    prepared = service.run_problem({"name": "Fixture", "unit": "min", "resources": ["Bench"],
                                    "jobs": [{"id": "Cut", "durations": {"Bench": 2}},
                                             {"id": "Pack", "durations": {"Bench": 2}, "after": ["Cut"]}]}, 1)
    run = service.save("run", {**prepared, "shared_workshop": {
        "lots": [{"uri": uri, "shared_finish": end, "alone_finish": 2, "shortages": [],
                  "requested_by": "2027-01-15"} for uri, end in zip(uris, (2, 4))],
        "jobs": {job: {"lot_uri": uri} for job, uri in zip(("Cut", "Pack"), uris)},
        "planning_start": "2027-01-15T23:54:00", "unit_seconds": 60,
    }})
    start = 2 if cutoff is not None else 0
    response = client.post(f"/api/records/{run['id']}/shared-workshop/variant",
                           json={"resource": "Bench", "start": start, "end": start + 3, "cutoff": cutoff})
    assert response.status_code == 200, response.json()
    variant = client.get("/api/records/" + response.json()["id"]).json()
    comparison = variant["shared_workshop"]
    assert comparison["comparison"]["base_uri"] == run["uri"]
    assert [(lot["reference_finish"], lot["shared_finish"], lot["reference_delta"])
            for lot in comparison["lots"]] == [(2, 2, 0) if cutoff is not None else (2, 5, 3), (4, 7, 3)]
    if cutoff is not None:
        assert comparison["comparison"]["fixed_jobs"] == 1
        assert variant["result"]["schedule"][0] == {"job": "Cut", "resource": "Bench", "start": 0, "end": 2}
    assert comparison["lots"][1]["calendar"]["shared"] == {"finish_at": "2027-01-16T00:01:00", "on_time": False}
    assert service.load(run["id"])["problem"]["unavailability"] == {}


def test_latest_shared_workshop_is_available_from_every_participating_lot(client):
    keys = ("fixture-alpha", "fixture-beta", "fixture-gamma", "fixture-other")
    refs = [{"uri": service.record_uri("problem", key)} for key in keys]
    with service.connect() as db:
        for key, ref in zip(keys, refs):
            service.insert_record(db, "problem", {"name": key, "lot": {"plan": ref}}, key=key)
    for count in (2, 3):
        run = service.save("run", {"name": "Fixture workshop", "result": {"schedule": []},
                                   "shared_workshop": {"lots": refs[:count]}})
    service.save("run", {"name": "Independent fixture", "result": {"schedule": []}})
    for key in keys[:3]:
        result = client.get(f"/api/records/{key}/lot/latest-shared-workshop")
        assert result.json()["uri"] == run["uri"]
    assert client.get(f"/api/records/{keys[3]}/lot/latest-shared-workshop").json() is None


def test_shared_workshop_refresh_uses_receipts_and_keeps_unchecked_estimates(monkeypatch):
    from dantzig import workshop

    shipment = {"uri": "hoard://hermes/shipment/fixture", "revision": "2"}
    reserve = {
        "operation": "reserve_inventory", "request_id": "fixture",
        "response": {"status": "done", "result": {"uri": "hoard://homehoard/collection/fixture", "revision": "1"},
                     "details": {"lines": [{"line_id": "Frame", "reserved": 3}]}},
    }
    monkeypatch.setattr("dantzig.handoffs.outgoing_for_plan", lambda key: [reserve])
    progress = {"lines": [{"line_id": "Frame", "received": 2}], "unread": [shipment], "sources": {},
                "coverage": [{"line_id": "Frame", "unit": "unit", "available": 5, "checking": 0},
                             {"line_id": "Panel", "unit": "unit", "available": 0, "checking": 2}]}
    monkeypatch.setattr("dantzig.handoffs.purchase_progress", lambda lot, origin, entries: progress)
    lots = {"plan": {"uri": "hoard://dantzig/plan/fixture", "revision": "1"}}
    assumptions = {"Frame": 1, "Panel": 4, "Other": 2}
    numbers, review = workshop.material_snapshot("fixture", lots, assumptions, True)
    assert numbers == {"Frame": 5, "Panel": 4, "Other": 2}
    assert [(row["reserved"], row["received"], row["estimated"]) for row in review["lines"]] == [
        (3, 2, False), (0, 0, True),
    ]
    assert review["unread"] == [shipment]
    assert assumptions == {"Frame": 1, "Panel": 4, "Other": 2}


def test_other_lot_picker_uses_editable_preparation_name_and_durations(client):
    ref = {"uri": "hoard://shannon/design/fixture", "revision": "1"}
    incoming = {"v": 1, "request_id": "picker-first", "flow_id": "picker", "origin": ref, "scope": {},
                "project": {"uri": "hoard://atlas/project/fixture", "revision": "1"},
                "payload": {"quantity": 3, "requested_by": "2027-01-15",
                            "parts": [{"line_id": "Panel", "part_ref": ref, "quantity": 1, "unit": "unit"}]}}
    first = client.post("/api/family/plan_from_parts", json=incoming).json()["result"]["uri"].rsplit("/", 1)[-1]
    second = client.post("/api/family/plan_from_parts", json={**incoming, "request_id": "picker-next"}).json()["result"]
    key = second["uri"].rsplit("/", 1)[-1]
    saved = client.get("/api/records/" + key).json()
    problem = {field: value for field, value in saved.items() if field not in ("id", "kind", "uri")}
    problem["name"] = "Prepared fixture"
    problem["jobs"].append({"id": "Pack", "durations": {"Preparation": 2}})
    client.post(f"/api/records/{key}/lot/draft", json={"problem": problem, "available": {}}).raise_for_status()
    choices = client.get(f"/api/records/{first}/lot/shared-candidates").json()
    assert choices == [{"id": key, "uri": second["uri"], "name": "Prepared fixture", "quantity": 3,
                        "requested_by": "2027-01-15", "jobs": 2, "without_duration": 1}]


@pytest.mark.parametrize("artifact", ["calendars", "tables"])
def test_shared_calendar_exports_each_projects_own_orders(client, monkeypatch, tmp_path, artifact):
    import csv
    projects = ["p1", "p2"]
    uris = [service.record_uri("problem", f"fixture-{key}") for key in projects]
    groups = [{"uri": uri, "name": label, "project": {"uri": "hoard://atlas/project/" + project},
               "calendar": {"shared": {"finish_at": "2027-01-16T00:01:00"}}}
              for uri, label, project in zip(uris, ("Lot A", "Lot B"), projects)]
    jobs = {"1 · Panel": {"lot_uri": uris[0], "job": "Panel", "locator": "job:Panel"},
            "2 · Panel": {"lot_uri": uris[1], "job": "Panel", "locator": "job:Panel"}}
    schedule = [{"job": job, "resource": "Bench", "start": index * 5, "end": (index + 1) * 5}
                for index, job in enumerate(jobs)]
    run = service.save("run", {"name": "Fixture", "result": {"schedule": schedule, "summary": {}, "unit": "min"},
                               "shared_workshop": {"lots": groups, "jobs": jobs,
                                                   "planning_start": "2027-01-15T23:51:00", "unit_seconds": 60}})

    for project in projects:
        (tmp_path / project).mkdir()

    def call(tool, args):
        key = args["project_id"]
        if tool == "atlas_location":
            return {"path": str(tmp_path / key), "relative_path": "hoards/dantzig"}
        assert tool == "atlas_file_register"
        return {"file": {"id": key + "-calendar"}}

    monkeypatch.setattr("dantzig.atlas._call", call)
    path = "/api/records/" + run["id"] + "/shared-workshop/"
    full = client.get(path + "calendar.ics")
    full.raise_for_status()
    assert full.content.count(b"BEGIN:VEVENT") == 2
    assert b"DTEND:20270116T000100" in full.content
    published = client.post(path + artifact).json()["projects"]
    assert [entry["uri"] for entry in published] == ["hoard://atlas/file/p1-calendar", "hoard://atlas/file/p2-calendar"]
    for index, (project, uri) in enumerate(zip(projects, uris)):
        if artifact == "tables":
            table, = (tmp_path / project).glob("*.csv")
            with table.open(encoding="utf-8-sig", newline="") as stream:
                row, = csv.DictReader(stream)
            assert row["lot"] == groups[index]["name"] and row["job"] == "Panel"
            assert row["source_uri"] == uri + "#job%3APanel"
            assert row["schedule_uri"] == run["uri"] + f"#job%3A{index + 1}%20%C2%B7%20Panel"
            start = "2027-01-15T23:51:00" if index == 0 else "2027-01-15T23:56:00"
            assert row["start_at"] == start and row["resource"] == "Bench"
            continue
        calendar, = (tmp_path / project).glob("*.ics")
        data = calendar.read_bytes()
        assert data.count(b"BEGIN:VEVENT") == 1
        assert ("URL:" + uri + "#job%3APanel").encode() in data
        uid = f"UID:{run['id']}-{index}@dantzig".encode()
        assert uid in data and uid in full.content


def test_shared_workshop_links_only_existing_source_projects(client, monkeypatch):
    projects = ["hoard://atlas/project/fixture-a", "hoard://atlas/project/fixture-b"]
    run = service.save("run", {"name": "Fixture", "result": {"schedule": []}, "shared_workshop": {"lots": [
        {"name": "Lot A", "project": {"uri": projects[0]}}, {"name": "Lot B", "project": {"uri": projects[1]}},
    ]}})
    sent = []

    def call(tool, arguments):
        sent.append((tool, arguments))
        return {"ok": True} if arguments["project_id"] == "fixture-a" else None

    monkeypatch.setattr("dantzig.atlas._call", call)
    response = client.post(f"/api/records/{run['id']}/shared-workshop/projects")
    assert response.json()["projects"] == [
        {"uri": projects[0], "title": "Lot A", "ok": True}, {"uri": projects[1], "title": "Lot B", "ok": False},
    ]
    assert sent == [("atlas_family_reference_save", {"project_id": "fixture-" + suffix, "uri": run["uri"], "title": "Fixture"})
                    for suffix in ("a", "b")]
    assert service.list_references(run["id"]) == [{"address": projects[0], "title": "Lot A"}]


@pytest.mark.parametrize("dated, third_lot", [(False, False), (True, False), (False, True)])
def test_saved_lots_compete_for_capacity_after_material_arrival(client, dated, third_lot):
    ref = {"uri": "hoard://shannon/design/fixture", "revision": "1"}

    def prepare(name, duration, available, release=0):
        response = client.post("/api/family/plan_from_parts", json={
            "v": 1, "request_id": name, "flow_id": name, "origin": ref, "scope": {},
            "project": {"uri": "hoard://atlas/project/fixture", "revision": "1"},
            "payload": {"quantity": 2, "requested_by": "2027-01-15",
                        "parts": [{"line_id": "Panel", "part_ref": ref, "quantity": 1, "unit": "unit"}]},
        })
        key = response.json()["result"]["uri"].rsplit("/", 1)[-1]
        record = client.get("/api/records/" + key).json()
        problem = {field: value for field, value in record.items() if field not in ("id", "kind", "uri")}
        problem["name"] = name
        problem["jobs"][0].update(durations={"Preparation": duration}, release=release)
        client.post(f"/api/records/{key}/lot/draft", json={
            "problem": problem, "available": {"Panel": available}, "available_at": 4,
        }).raise_for_status()
        return key

    first, second = prepare("Fixture lot A", 6, 2), prepare("Fixture lot B", 4, 1)
    request = {"other_id": second}
    third = prepare("Fixture lot C", 2, 2, release=10) if third_lot else None
    if third:
        request = {"other_ids": [second, third, second]}
    if dated:
        request["planning_start"] = "2027-01-15T23:51:00"
    result = client.post(f"/api/records/{first}/lot/shared-workshop", json=request)
    result.raise_for_status()
    run = client.get("/api/records/" + result.json()["id"]).json()
    schedule = sorted(run["result"]["schedule"], key=lambda row: row["start"])
    expected_schedule = [("1 · Panel", 0, 6), ("2 · Panel", 6, 10)]
    expected_finishes = [(6, 6, 0), (8, 10, 2)]
    if third:
        expected_schedule.append(("3 · Panel", 10, 12))
        expected_finishes.append((12, 12, 0))
        assert run["shared_workshop"]["jobs"]["3 · Panel"]["lot_uri"] == service.record_uri("problem", third)
    assert [(row["job"], row["start"], row["end"]) for row in schedule] == expected_schedule
    assert [(lot["alone_finish"], lot["shared_finish"], lot["delta"]) for lot in run["shared_workshop"]["lots"]] == expected_finishes
    assert run["shared_workshop"]["lots"][1]["shortages"][0]["available_at"] == 4
    assert run["shared_workshop"]["jobs"]["2 · Panel"] == {
        "lot_uri": service.record_uri("problem", second), "job": "Panel", "locator": "job:Panel",
    }
    if dated:
        assert run["shared_workshop"]["planning_start"] == request["planning_start"]
        assert run["result"]["weighted_tardiness"] == 1
        assert run["shared_workshop"]["lots"][1]["calendar"] == {
            "alone": {"finish_at": "2027-01-15T23:59:00", "on_time": True},
            "shared": {"finish_at": "2027-01-16T00:01:00", "on_time": False},
        }
    else:
        assert "calendar" not in run["shared_workshop"]["lots"][1]


def test_lot_comparison_keeps_extra_resource_closures_out_of_the_baseline(client):
    ref = {"uri": "hoard://shannon/design/fixture", "revision": "1"}
    problem = {"name": "Fixture workshop", "unit": "min", "resources": ["Bench"],
               "lot": {"quantity": 3, "parts": [{"line_id": "Frame", "part_ref": ref, "quantity": 2, "unit": "unit"}]},
               "jobs": [{"id": "Frame", "material_line": "Frame", "durations": {"Bench": 2}}],
               "unavailability": {"Bench": [{"start": 2, "end": 4}]}}
    closures = [{"resource": "Bench", "start": 4, "end": 9}, {"resource": "Bench", "start": 10, "end": 11}]
    response = client.post("/api/lots/compare", json={
        "problem": problem, "available": {"Frame": 4}, "available_at": 5, "variant_closures": closures,
    })
    response.raise_for_status()
    record = client.get("/api/records/" + response.json()["id"]).json()
    base = client.get("/api/records/" + record["base_id"]).json()
    variant = client.get("/api/records/" + record["variant_id"]).json()
    assert record["lot_review"]["variant_closures"] == closures
    assert base["problem"]["unavailability"] == problem["unavailability"]
    assert base["result"]["schedule"][0]["start"] == 0
    assert variant["result"]["schedule"][0]["start"] == 11
    assert record["lot_review"]["finish_delta"] == 11


def test_repeat_lot_creates_independent_batch_from_workshop_draft(client):
    part = {"uri": "hoard://shannon/design/fixture", "revision": "2"}
    delivery = client.post("/api/family/plan_from_parts", json={
        "v": 1, "request_id": "repeat-intake", "flow_id": "fixture", "origin": part, "scope": {},
        "project": {"uri": "hoard://atlas/project/fixture", "revision": "1"},
        "payload": {"parts": [{"line_id": "Frame", "part_ref": part, "quantity": 2, "unit": "unit"}],
                    "quantity": 3, "requested_by": "2027-01-15"},
    }).json()
    key = delivery["result"]["uri"].rsplit("/", 1)[-1]
    path = "/api/records/" + key
    original = client.get(path).json()
    problem = {field: value for field, value in original.items() if field not in {"id", "kind", "uri"}}
    problem["jobs"][0]["durations"] = {"Preparation": 8}
    client.post(path + "/lot/draft", json={"problem": problem, "available": {"Frame": 2}}).raise_for_status()
    repeated = client.post(path + "/lot/repeat", json={
        "quantity": 5, "name": "Second series", "requested_by": "2027-02-01",
    }).json()
    assert repeated["id"] != key and repeated["lot"]["plan"]["uri"] == repeated["uri"]
    assert repeated["lot"]["origin"] == original["lot"]["plan"]
    assert repeated["lot"]["parts"] == original["lot"]["parts"]
    assert (repeated["lot"]["quantity"], repeated["lot"]["requested_by"]) == (5, "2027-02-01")
    assert repeated["jobs"][0]["durations"] == {"Preparation": 8}
    assert repeated["name"] == "Second series"
    assert client.get(f"/api/records/{repeated['id']}/lot/draft").json() is None
    assert client.get(path).json()["lot"]["quantity"] == 3


def test_list_received_lots_excludes_copies_with_the_same_title(client):
    part = {"uri": "hoard://shannon/design/fixture", "revision": "2"}
    delivery = client.post("/api/family/plan_from_parts", json={
        "v": 1, "request_id": "history-intake", "flow_id": "fixture", "origin": part, "scope": {},
        "project": {"uri": "hoard://atlas/project/fixture", "revision": "1"},
        "payload": {"parts": [{"line_id": "Frame", "part_ref": part, "quantity": 2, "unit": "unit"}],
                    "quantity": 3, "requested_by": "2027-01-15"},
    }).json()
    key = delivery["result"]["uri"].rsplit("/", 1)[-1]
    original = client.get("/api/records/" + key).json()
    draft = {field: value for field, value in original.items() if field not in {"id", "kind", "uri"}}
    draft["jobs"][0]["durations"] = {"Preparation": 2}
    client.post("/api/problems", json=draft).raise_for_status()
    results = client.get("/api/records", params={"query": "frame", "received_lots": True}).json()
    assert len(results) == 1
    assert (results[0]["id"], results[0]["requested_by"], results[0]["received_lot"]) == (key, "2027-01-15", True)


def test_saved_workshop_draft_reopens_at_the_received_lot(client):
    part = {"uri": "hoard://shannon/design/fixture", "revision": "2"}
    delivery = client.post("/api/family/plan_from_parts", json={
        "v": 1, "request_id": "draft-intake", "flow_id": "draft-flow", "origin": part, "scope": {},
        "project": {"uri": "hoard://atlas/project/fixture", "revision": "1"},
        "payload": {"parts": [{"line_id": "Frame", "part_ref": part, "quantity": 2, "unit": "unit"}],
                    "quantity": 3, "requested_by": "2027-01-15"},
    }).json()
    key = delivery["result"]["uri"].rsplit("/", 1)[-1]
    record_path = f"/api/records/{key}"
    draft_path = record_path + "/lot/draft"
    original = client.get(record_path).json()
    assert client.get(draft_path).json() is None
    problem = {field: value for field, value in original.items() if field not in {"id", "kind", "uri"}}
    problem["jobs"] = [*problem["jobs"], {"id": "Assembly", "material_lines": ["Frame"], "durations": {}}]
    draft = {"problem": problem, "available": {"Frame": 4}, "available_at": 6, "arrival_by_line": {"Frame": 10}}
    assert client.post(draft_path, json=draft).status_code == 200
    draft["available"]["Frame"] = 5
    saved = client.post(draft_path, json=draft).json()
    assert client.get(draft_path).json() == saved
    assert saved["available"] == {"Frame": 5} and saved["arrival_by_line"] == {"Frame": 10}
    assert [job["id"] for job in saved["problem"]["jobs"]] == ["Frame", "Assembly"]
    assert client.get(record_path).json() == original


def test_lot_handoffs_recover_reservation_and_track_only_outstanding_parts(client, monkeypatch):
    delivered = {}
    calls = []
    part = {"uri": "hoard://vulcan/model/fixture", "locator": "part:case", "revision": "2"}
    location = {"uri": "hoard://homehoard/room/fixture", "revision": "3"}
    envelope = {"v": 1, "request_id": "fictional-intake-2", "flow_id": "fictional-lot", "origin": part,
                "scope": {"sphere": "work", "project": "demo"},
                "project": {"uri": "hoard://atlas/project/demo", "revision": "5"},
                "payload": {"parts": [{"line_id": "case", "part_ref": part, "quantity": 2, "unit": "unit"}],
                            "quantity": 3, "requested_by": "2027-01-15"}}

    def call(app, tool, args, *, timeout):
        calls.append((app, tool))
        request_id = args["request_id"]
        if tool == "family_delivery_get":
            return {"ok": True, "result": delivered[request_id]}
        assert args["v"] == 1 and args["flow_id"] == envelope["flow_id"]
        assert args["scope"] == envelope["scope"] and args["project"] == envelope["project"]
        assert args["origin"] == ref
        if tool == "reserve_inventory":
            assert (app, args["payload"]["location"], args["payload"]["plan"]) == ("homehoard", location, ref)
            line, = args["payload"]["parts"]
            assert line["quantity"] == 6 and line["part_ref"] == part
            delivered[request_id] = {"status": "done", "request_id": request_id,
                "result": {"uri": "hoard://homehoard/collection/fixture", "locator": "line:case", "revision": "4"},
                "outputs": [], "details": {"lines": [{"line_id": "case", "reserved": 4, "missing": 2, "unit": "unit"}]}}
            return {"ok": False}
        assert app == "hermes" and tool == "track_purchase_lines"
        assert args["payload"] == {"lines": [{"line_id": "case", "item": part, "quantity": 2, "unit": "unit"}],
                                   "currency": "EUR", "order_ref": "PO-fixture"}
        return {"ok": True, "result": {"status": "done", "request_id": request_id,
                  "result": {"uri": "hoard://hermes/shipment/fixture", "locator": "line:case", "revision": "6"},
                  "outputs": [], "details": {}}}

    monkeypatch.setattr("dantzig.handoffs.family.call", call)
    ref = client.post("/api/family/plan_from_parts", json=envelope).json()["result"]
    path = "/api/records/" + ref["uri"].rsplit("/", 1)[-1] + "/lot/"
    assert client.post(path + "reserve", json=location).json()["status"] == "failed"
    reservation = client.post(path + "reserve", json=location).json()
    assert reservation["result"]["revision"] == "4"
    assert client.post(path + "reserve", json=location).json() == reservation
    purchase = client.post(path + "purchases", json={"currency": "EUR", "order_ref": "PO-fixture"}).json()
    assert purchase["result"]["revision"] == "6"
    assert [entry["response"] for entry in client.get(path + "handoffs").json()] == [purchase, reservation]
    assert calls == [("homehoard", "reserve_inventory"), ("homehoard", "family_delivery_get"),
                     ("hermes", "track_purchase_lines")]


def test_complete_lot_reservation_across_locations_counts_confirmed_collections(client, monkeypatch):
    item = {"uri": "hoard://shannon/design/fixture", "revision": "2"}
    plan = client.post("/api/family/plan_from_parts", json={
        "v": 1, "request_id": "multi-room-intake", "flow_id": "fixture", "origin": item, "scope": {},
        "project": {"uri": "hoard://atlas/project/fixture", "revision": "1"},
        "payload": {"quantity": 3, "requested_by": "2027-01-15",
                    "parts": [{"line_id": "Frame", "part_ref": item, "quantity": 2, "unit": "unit"}]},
    }).json()["result"]
    path = "/api/records/" + plan["uri"].rsplit("/", 1)[-1] + "/lot/"
    sent = []

    def call(app, tool, args, *, timeout):
        payload = args["payload"]
        sent.append(payload)
        if tool == "reserve_inventory":
            room = payload["location"]["uri"].rsplit("/", 1)[-1]
            reserved = 4 if room == "first" else 1
            quantity = payload["parts"][0]["quantity"]
            assert "only_missing" not in payload["location"]
            ref = {"uri": "hoard://homehoard/collection/" + room, "revision": "1"}
            details = {"lines": [{"line_id": "Frame", "reserved": reserved, "missing": quantity - reserved, "unit": "unit"}]}
            return {"ok": True, "result": {"status": "done", "result": ref, "details": details}}
        assert tool == "track_purchase_lines"
        return {"ok": True, "result": {"status": "done"}}

    monkeypatch.setattr("dantzig.handoffs.family.call", call)
    first = {"uri": "hoard://homehoard/room/first", "revision": "1"}
    second = {"uri": "hoard://homehoard/room/second", "revision": "1", "only_missing": True}
    assert client.post(path + "reserve", json=first).json()["status"] == "done"
    response = client.post(path + "reserve", json=second).json()
    assert response["status"] == "done" and client.post(path + "reserve", json=second).json() == response
    summary = client.get(path + "handoffs", params={"summary": True}).json()
    assert summary["reserved"] == {"Frame": 5}
    assert len(summary["deliveries"]) == 2
    coverage, = client.get(path + "purchase-receipts").json()["coverage"]
    assert coverage["available"] == 5 and coverage["uncovered"] == 1
    assert client.post(path + "purchases", json={"currency": "EUR", "order_ref": "fixture"}).json()["status"] == "done"
    assert [payload["parts"][0]["quantity"] for payload in sent[:2]] == [6, 2]
    assert sent[2]["lines"][0]["quantity"] == 1


def test_lot_uses_received_purchase_quantities_once_per_shipment(client, monkeypatch):
    item = {"uri": "hoard://shannon/design/fixture", "locator": "part:case", "revision": "2"}
    plan = client.post("/api/family/plan_from_parts", json={
        "v": 1, "request_id": "fixture-parts", "flow_id": "fixture", "origin": item, "scope": {"sphere": "work"},
        "project": {"uri": "hoard://atlas/project/fixture", "revision": "1"},
        "payload": {"quantity": 3, "requested_by": "2027-01-15",
                    "parts": [{"line_id": "case", "part_ref": item, "quantity": 2, "unit": "unit"}]},
    }).json()["result"]
    key = plan["uri"].rsplit("/", 1)[-1]
    path = "/api/records/" + key + "/lot/"
    queries = []

    def call(app, tool, args, *, timeout):
        if tool == "shipment_purchase_lines":
            queries.append(args["shipment"])
            amount = 0.25 if args["shipment"] == "parcel-b" else 0.75
            receipts = [{"id": "delivery-" + args["shipment"], "received_at": "2027-01-03T11:00:00+00:00",
                         "url": "/shipments/#/envio/" + args["shipment"] + "?panel=purchase-lines&receipt=fixture",
                         "lines": [{"line_id": "case", "quantity": amount}]}]
            return {"ok": True, "result": {"order": {"origin": plan, "lines": [
                {"line_id": "case", "item": item, "received": amount, "pending": 1 - amount, "unit": "unit"},
            ], "receipts": receipts}}}
        inventory = tool == "reserve_inventory"
        shipment = "parcel-b" if args["payload"].get("order_ref") == "third" else "parcel-a"
        ref = {"uri": "hoard://homehoard/collection/fixture" if inventory else "hoard://hermes/shipment/" + shipment,
               "revision": "1"}
        details = {"lines": [{"line_id": "case", "reserved": 4, "missing": 2, "unit": "unit"}]} if inventory else {}
        return {"ok": True, "result": {"status": "done", "result": ref, "details": details}}

    monkeypatch.setattr("dantzig.handoffs.family.call", call)
    location = {"uri": "hoard://homehoard/room/fixture", "revision": "1"}
    assert client.post(path + "reserve", json=location).json()["status"] == "done"
    for order_ref in ("first", "second", "third"):
        assert client.post(path + "purchases", json={"currency": "EUR", "order_ref": order_ref}).json()["status"] == "done"
    response = client.get(path + "purchase-receipts")
    response.raise_for_status()
    assert response.json()["unread"] == []
    line = response.json()["lines"][0]
    receipts = line.pop("receipts")
    assert line == {"line_id": "case", "unit": "unit", "received": 1.0, "pending": 1.0, "reserved": 4, "available": 5.0}
    assert [(entry["ref"], entry["quantity"]) for entry in receipts] == [
        ({"uri": "hoard://hermes/shipment/parcel-b", "locator": "receipt:delivery-parcel-b"}, 0.25),
        ({"uri": "hoard://hermes/shipment/parcel-a", "locator": "receipt:delivery-parcel-a"}, 0.75),
    ]
    assert receipts[0]["path"] == "/shipments/#/envio/parcel-b?panel=purchase-lines&receipt=fixture"
    assert queries == ["parcel-b", "parcel-a"]
    reservation, *purchases = response.json()["sources"]["case"]
    assert reservation == {"kind": "reservation", "ref": {"uri": "hoard://homehoard/collection/fixture", "revision": "1"},
                           "reserved": 4}
    assert [(source["ref"]["uri"], source["received"], source["pending"]) for source in purchases] == [
        ("hoard://hermes/shipment/parcel-b", 0.25, 0.75), ("hoard://hermes/shipment/parcel-a", 0.75, 0.25),
    ]


def test_buy_uncovered_uses_linked_order_balance_and_reuses_the_request(client, monkeypatch):
    item = {"uri": "hoard://shannon/design/fixture", "revision": "2"}
    plan = client.post("/api/family/plan_from_parts", json={
        "v": 1, "request_id": "uncovered-intake", "flow_id": "fixture", "origin": item, "scope": {},
        "project": {"uri": "hoard://atlas/project/fixture", "revision": "1"},
        "payload": {"quantity": 3, "requested_by": "2027-01-15",
                    "parts": [{"line_id": "frame", "part_ref": item, "quantity": 2, "unit": "unit"}]},
    }).json()["result"]
    path = "/api/records/" + plan["uri"].rsplit("/", 1)[-1] + "/lot/"
    sent = []

    def call(app, tool, args, *, timeout):
        if tool == "reserve_inventory":
            return {"ok": True, "result": {"status": "done", "details": {
                "lines": [{"line_id": "frame", "reserved": 3, "missing": 3, "unit": "unit"}]}}}
        if tool == "shipment_purchase_lines":
            order = {"origin": plan, "lines": [{"line_id": "frame", "item": item, "unit": "unit",
                                               "received": 1, "pending": 1}]}
            return {"ok": True, "result": {"order": order}}
        payload = args["payload"]
        sent.append(payload)
        return {"ok": True, "result": {"status": "done", "request_id": args["request_id"],
                                       "result": {"uri": "hoard://hermes/shipment/" + payload["order_ref"], "revision": "1"}}}

    monkeypatch.setattr("dantzig.handoffs.family.call", call)
    client.post(path + "reserve", json={"uri": "hoard://homehoard/room/fixture", "revision": "1"}).raise_for_status()
    client.post(path + "purchases", json={"currency": "EUR", "order_ref": "first"}).raise_for_status()
    coverage, = client.get(path + "purchase-receipts").json()["coverage"]
    assert coverage == {"line_id": "frame", "unit": "unit", "required": 6, "available": 4,
                        "pending": 1, "checking": 0, "uncovered": 1}
    request = {"currency": "EUR", "order_ref": "second", "only_uncovered": True}
    delivery = client.post(path + "purchases", json=request).json()
    assert delivery["status"] == "done"
    assert client.post(path + "purchases", json=request).json() == delivery
    assert [entry["lines"][0]["quantity"] for entry in sent] == [3, 1]


def test_lot_resumes_a_failed_send_with_its_original_material_quantities(client, monkeypatch):
    item = {"uri": "hoard://shannon/design/fixture", "revision": "2"}
    plan = client.post("/api/family/plan_from_parts", json={
        "v": 1, "request_id": "fixture-parts", "flow_id": "fixture", "origin": item, "scope": {"sphere": "work"},
        "project": {"uri": "hoard://atlas/project/fixture", "revision": "1"},
        "payload": {"quantity": 3, "requested_by": "2027-01-15",
                    "parts": [{"line_id": "case", "part_ref": item, "quantity": 2, "unit": "unit"}]},
    }).json()["result"]
    key = plan["uri"].rsplit("/", 1)[-1]
    path = "/api/records/" + key + "/lot/"
    sent = []

    def call(app, tool, args, *, timeout):
        if tool == "family_delivery_get":
            return {"ok": True, "result": {"status": "missing", "request_id": args["request_id"]}}
        if tool == "reserve_inventory":
            reserved = 4 if args["payload"]["location"]["uri"].endswith("/first") else 5
            return {"ok": True, "result": {"status": "done", "details": {
                "lines": [{"line_id": "case", "reserved": reserved, "missing": 6 - reserved, "unit": "unit"}],
            }}}
        sent.append(args)
        if len(sent) == 1:
            return {"ok": False}
        return {"ok": True, "result": {"status": "done", "result": {
            "uri": "hoard://hermes/shipment/fixture", "revision": "8",
        }}}

    monkeypatch.setattr("dantzig.handoffs.family.call", call)
    client.post(path + "reserve", json={"uri": "hoard://homehoard/room/first", "revision": "1"}).raise_for_status()
    failed = client.post(path + "purchases", json={"currency": "EUR", "order_ref": "original"}).json()
    request_id = failed["request_id"]
    assert client.get(path + "handoffs").json()[0]["request_id"] == request_id
    client.post(path + "reserve", json={"uri": "hoard://homehoard/room/second", "revision": "1"}).raise_for_status()
    resumed = client.post(path + "handoffs/" + request_id + "/resume").json()
    assert resumed["result"]["revision"] == "8"
    assert len(sent) == 2 and sent[0] == sent[1]
    assert sent[1]["payload"]["lines"][0]["quantity"] == 2


def test_inventory_location_search_returns_destination_references_from_stock_provider(client, monkeypatch):
    def call(app, tool, args, *, timeout):
        assert (app, tool, args) == ("homehoard", "home_list_location", {"location": "Fixture", "limit": 1})
        return {"ok": True, "result": {"status": "ambiguous", "exported_at": 400, "locations": [
            {"name": "Room", "path": "Fixture / Room", "uri": "hoard://homehoard/room/sample"},
            {"name": "Container", "path": "Fixture / Container", "uri": "hoard://homehoard/container/sample",
             "revision": "native"},
        ]}}

    monkeypatch.setattr("dantzig.handoffs.family.call", call)
    response = client.get("/api/lots/inventory-locations", params={"query": "Fixture"})
    assert response.json() == {"status": "found", "locations": [
        {"name": "Room", "path": "Fixture / Room", "ref": {"uri": "hoard://homehoard/room/sample", "revision": "400"}},
        {"name": "Container", "path": "Fixture / Container",
         "ref": {"uri": "hoard://homehoard/container/sample", "revision": "native"}},
    ]}
