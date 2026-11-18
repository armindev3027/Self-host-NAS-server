"""Unit tests for direct emergency SPA fallback serving on :8090 when Caddy is down."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient


def test_fallback_spa_serves_index_assets_and_blocks_traversal(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    dist = tmp_path / "dist"
    assets = dist / "assets"
    assets.mkdir(parents=True)
    (dist / "index.html").write_text("<html><body>NAS HUB</body></html>", encoding="utf-8")
    (assets / "app.js").write_text("console.log('ok');", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("top-secret", encoding="utf-8")
    monkeypatch.setenv("SELFHOST_NAS_DIST", str(dist))

    r_root = client.get("/")
    assert r_root.status_code == 200
    assert "NAS HUB" in r_root.text
    assert r_root.headers.get("cache-control") == "no-cache, must-revalidate"

    r_asset = client.get("/assets/app.js")
    assert r_asset.status_code == 200
    assert "immutable" in r_asset.headers.get("cache-control", "")

    r_api_404 = client.get("/api/unknown-route")
    assert r_api_404.status_code == 404
    assert r_api_404.json()["detail"] == "Not found"

    r_trav = client.get("/../secret.txt")
    assert "top-secret" not in r_trav.text
