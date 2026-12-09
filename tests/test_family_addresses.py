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
    (f"hoard://dantzig/run/{UUID}", None, f"/#/record/{UUID}"),
    (f"hoard://dantzig/catalog/{UUID}", None, f"/configurator#/catalog/{UUID}"),
    (f"hoard://dantzig/export/{UUID}", None, f"/api/exports/{UUID}"),
]
NOT_LINKED = ["hoard://dantzig/configuration/c1", "hoard://dantzig/plan/a/b"]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    with TestClient(app) as c:
        yield c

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
    assert answer["errors"] == [] and answer["patterns"] == len(declared) == 4
    assert declared[0]["path"] == declared[1]["path"] == family_related.OPEN_PATH


def test_each_uri_opens_the_exact_page(tmp_path):
    answer = _hub_resolve(tmp_path, [[u, loc] for u, loc, _ in CASES] + [[u, None] for u in NOT_LINKED])
    results = answer["results"]
    for (uri, locator, path), res in zip(CASES, results):
        assert res["ok"] and res["exact"], (uri, res)
        assert res["url"] == "http://app.test" + path, (uri, locator, res["url"])
    for uri, res in zip(NOT_LINKED, results[len(CASES):]):
        assert res["exact"] is False and res["url"] == "http://app.test/", uri


def test_the_routes_exist_in_the_interface(client):
    planner = (STATIC / "planner.js").read_text(encoding="utf-8")
    assert "/^#\\/record\\/([A-Za-z0-9-]{1,64})$/.exec(location.hash)" in planner
    assert "if (wantedAtLoad) await openRecord(wantedAtLoad);" in planner and 'addEventListener("hashchange"' in planner
    assert 'await api("/api/records/" + encodeURIComponent(id))' in planner
    configurator = (ROOT / "dantzig" / "configurator" / "static" / "configurator.html").read_text(encoding="utf-8")
    assert "/^#\\/catalog\\/([A-Za-z0-9_-]{1,64})$/.exec(location.hash)" in configurator
    page = client.get("/")
    assert page.status_code == 200 and '<hoard-related id="related"' in page.text
    assert '<script type="module" src="/api/family/related.js"></script>' in page.text
    assert client.get("/configurator").status_code == 200
    script = client.get("/api/family/related.js")
    assert script.status_code == 200 and "customElements.define" in script.text
    saved = client.post("/api/problems", json=service.example()).json()
    assert family_related.ID_RE.match(saved["id"])                                  # what the route's pattern accepts
    assert client.get(f"/api/records/{saved['id']}").json()["kind"] == "problem"
    exported = client.post("/api/exports", json={"document": service.example(), "kind": "problem"}).json()
    assert exported["url"] == f"/api/exports/{exported['id']}" and client.get(exported["url"]).status_code == 200


def test_related_asks_the_plan_name_in_the_personal_scope(client, memory):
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
    assert asked["scope"] == {"sphere": "personal"}
    assert [item["uri"] for item in body["items"]] == ["hoard://links/link/l1"]     # no own items, no other sphere


def test_a_draft_an_unknown_record_or_another_kind_asks_nothing(client, memory):
    saved = client.post("/api/problems", json=service.example()).json()
    for uri in ("hoard://dantzig/plan/nope", f"hoard://dantzig/run/{saved['id']}", f"hoard://dantzig/catalog/{saved['id']}",
                "hoard://dantzig/plan/..%2Fx", "hoard://links/link/l1", ""):
        body = client.get("/api/family/related", params={"uri": uri, "title": "A page title", "text": "page text"}).json()
        assert body["reason"] == "no_query" and body["items"] == [], uri
    assert memory == []