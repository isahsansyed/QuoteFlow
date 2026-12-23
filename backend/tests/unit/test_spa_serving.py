"""SPA/static serving: Node production behaviour, minus its API swallow."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.repositories.file_store import FileStore

INDEX = "<!doctype html><title>QuoteFlow</title><div id=root></div>"


@pytest.fixture()
def dist(tmp_path: Path) -> Path:
    """A minimal vite-build-shaped dist directory."""
    build = tmp_path / "dist"
    (build / "assets").mkdir(parents=True)
    (build / "index.html").write_text(INDEX)
    (build / "assets" / "index-abc123.js").write_text("console.log(1)")
    (build / "assets" / "index-abc123.css").write_text("body{}")
    (build / "favicon.svg").write_text("<svg/>")
    return build


def _client(tmp_path: Path, dist: Path) -> TestClient:
    app = create_app(FileStore(tmp_path / "store.json"), frontend_dist=dist)
    return TestClient(app)


def test_root_and_deep_links_serve_index(tmp_path: Path, dist: Path) -> None:
    client = _client(tmp_path, dist)
    for path in ("/", "/quotes", "/clients/CLI-001", "/index.html"):
        response = client.get(path)
        assert response.status_code == 200, path
        assert response.text == INDEX, path
        assert response.headers["content-type"].startswith("text/html")
        assert response.headers["cache-control"] == "public, max-age=0"


def test_assets_serve_with_content_types(tmp_path: Path, dist: Path) -> None:
    client = _client(tmp_path, dist)
    js = client.get("/assets/index-abc123.js")
    assert js.status_code == 200
    assert js.text == "console.log(1)"
    assert "javascript" in js.headers["content-type"]
    css = client.get("/assets/index-abc123.css")
    assert css.headers["content-type"].startswith("text/css")
    assert client.get("/favicon.svg").headers["content-type"].startswith("image/svg")


def test_head_works_and_missing_asset_falls_back(tmp_path: Path, dist: Path) -> None:
    client = _client(tmp_path, dist)
    head = client.head("/assets/index-abc123.js")
    assert head.status_code == 200
    assert head.content == b""
    # Node's fallback answers unknown paths with the shell, assets too.
    assert client.get("/assets/gone.js").text == INDEX


def test_api_routes_win_and_unknown_api_404s_as_json(
    tmp_path: Path, dist: Path
) -> None:
    client = _client(tmp_path, dist)
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["ok"] is True
    for path in ("/api/nope", "/api/quotes/QT-9999/extra"):
        response = client.get(path)
        assert response.status_code == 404, path
        assert response.json() == {"ok": False, "error": "Not found."}


def test_traversal_never_escapes_dist(tmp_path: Path, dist: Path) -> None:
    (tmp_path / "secret.txt").write_text("top secret")
    (dist / "escape.txt").symlink_to(tmp_path / "secret.txt")
    client = _client(tmp_path, dist)
    # "/../" is normalised away by the HTTP client before it reaches
    # the app, landing on the SPA shell; the rest reach the handler
    # and must 404. In every case the secret is never served.
    for path, expected in (
        ("/../secret.txt", 200),
        ("/%2e%2e/secret.txt", 404),
        ("/assets/../../secret.txt", 200),
        ("/escape.txt", 404),
    ):
        response = client.get(path)
        assert "top secret" not in response.text, path
        assert response.status_code == expected, path


def test_missing_dist_boots_api_only(tmp_path: Path) -> None:
    client = _client(tmp_path, tmp_path / "no-build-here")
    assert client.get("/api/health").status_code == 200
    assert client.get("/").status_code == 404
