"""Authentication, CSRF, and first-run setup security tests."""

from __future__ import annotations

from fastapi.testclient import TestClient

from .conftest import CSRF_HEADERS


def test_unauthenticated_blocked(client: TestClient) -> None:
    st = client.get("/api/auth/state")
    assert st.status_code == 200
    assert st.json()["initialized"] is False
    assert st.json()["authenticated"] is False

    res = client.get("/api/system/overview")
    assert res.status_code == 401


def test_setup_blocks_second_attempt_and_requires_csrf(client: TestClient) -> None:
    no_csrf = client.post("/api/auth/setup", json={"username": "nasadmin", "password": "secret123456789"})
    assert no_csrf.status_code == 403

    ok = client.post("/api/auth/setup", json={"username": "nasadmin", "password": "secret123456789"}, headers=CSRF_HEADERS)
    assert ok.status_code == 200
    assert ok.json()["username"] == "nasadmin"

    dup = client.post("/api/auth/setup", json={"username": "attacker", "password": "secret123456789"}, headers=CSRF_HEADERS)
    assert dup.status_code == 409


def test_login_logout_and_change_password(client: TestClient) -> None:
    client.post("/api/auth/setup", json={"username": "admin", "password": "pass-one-long"}, headers=CSRF_HEADERS)
    client.post("/api/auth/logout", headers=CSRF_HEADERS)

    bad = client.post("/api/auth/login", json={"username": "admin", "password": "wrong"}, headers=CSRF_HEADERS)
    assert bad.status_code == 401

    good = client.post("/api/auth/login", json={"username": "admin", "password": "pass-one-long"}, headers=CSRF_HEADERS)
    assert good.status_code == 200

    chg = client.post(
        "/api/auth/password",
        json={"current_password": "pass-one-long", "new_password": "pass-two-strong"},
        headers=CSRF_HEADERS,
    )
    assert chg.status_code == 200

    client.post("/api/auth/logout", headers=CSRF_HEADERS)
    relogin = client.post("/api/auth/login", json={"username": "admin", "password": "pass-two-strong"}, headers=CSRF_HEADERS)
    assert relogin.status_code == 200
