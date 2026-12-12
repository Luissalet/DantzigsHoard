"""The shared agent route (/api/agent/tools, /api/agent/call) runs the MCP server's own tools, so the Hub's proxy
reaches Dantzig; a family delivery repeated with the same request_id is answered from its receipt."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from dantzig.app import app
from dantzig.hoard_link.tokens import read_or_create_token


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DANTZIG_DATA", str(tmp_path))
    token = read_or_create_token(tmp_path / "mcp-token")
    with TestClient(app) as c:
        c.headers["Authorization"] = "Bearer " + token
        yield c


def call(client, name, arguments=None):
    return client.post("/api/agent/call", json={"name": name, "arguments": arguments or {}, "caller": "test"})


def test_catalogue_lists_the_mcp_tools(client):
    body = client.get("/api/agent/tools").json()
    names = {t["name"] for t in body["tools"]}
    assert {"dantzig_example", "dantzig_validate", "plan_from_parts", "family_delivery_get"} <= names
    example = next(t for t in body["tools"] if t["name"] == "dantzig_example")
    assert example["annotations"]["readOnlyHint"] is True
    assert example["inputSchema"]["type"] == "object"


def test_call_runs_the_tool_and_maps_errors(client):
    answer = call(client, "dantzig_example")
    assert answer.status_code == 200 and isinstance(answer.json(), dict) and answer.json()
    assert call(client, "no_such_tool").status_code == 404
    assert call(client, "dantzig_replan_draft", {"record_id": 3}).status_code == 400


def test_call_needs_the_token(client):
    del client.headers["Authorization"]
    assert call(client, "dantzig_example").status_code == 401


def test_unknown_delivery_is_missing(client):
    body = call(client, "family_delivery_get", {"request_id": "prueba-sin-entrega"}).json()
    assert body["request_id"] == "prueba-sin-entrega" and body["status"] == "missing"
