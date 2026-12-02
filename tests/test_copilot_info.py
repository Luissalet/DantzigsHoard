"""Regression coverage for the Copilot metadata and explicit discovery routes."""
import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from dantzig.hoard_link import copilot, where


def test_plain_info_never_waits_for_discovery(tmp_path, monkeypatch):
    app = FastAPI()
    target = "http://127.0.0.1:7000"
    app.include_router(copilot.make_copilot_router("dantzig", tmp_path, faustus_urls=[target]))
    probes = []

    def discover(urls, *_args, **_kwargs):
        probes.append(tuple(urls))
        return urls

    def upstream(request):
        assert request.url.path == "/api/hoard-copilot/capabilities"
        return httpx.Response(200, json={"contract_version": 1})

    async_client = httpx.AsyncClient
    monkeypatch.setattr(where, "faustus_urls", discover)
    monkeypatch.setattr(httpx, "AsyncClient",
                        lambda **kwargs: async_client(transport=httpx.MockTransport(upstream), **kwargs))

    with TestClient(app) as client:
        response = client.get("/api/copilot/info")
        assert response.status_code == 200
        assert probes == []
        cold = response.json()
        assert cold["app_id"] == "dantzig"
        assert cold["destination"] == "unknown"
        assert cold["settings_url"] is None

        checked = client.get("/api/copilot/info?recheck=1")
        assert checked.status_code == 200
        assert probes == [(target,)]
        assert checked.json()["destination"] == "pc"
        assert checked.json()["settings_url"] == f"{target}/studio/settings"
        assert checked.json()["data_space_id"] == cold["data_space_id"]
        assert client.get("/api/copilot/info").json() == checked.json()
        assert probes == [(target,)]


def test_launcher_explicitly_requests_discovery(tmp_path):
    app = FastAPI()
    copilot.install_copilot(app, "dantzig", tmp_path, inject=False)
    with TestClient(app) as client:
        launcher = client.get("/api/copilot/launcher.js")
    assert launcher.status_code == 200
    assert "fetch('/api/copilot/info?recheck=1'" in launcher.text
