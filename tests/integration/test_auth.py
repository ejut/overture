import re
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from overture.config import get_settings
from overture.db.engine import get_engine
from overture.db.tables import Session

CSRF = {"x-overture-client": "1"}
PW = "correct horse battery"


@pytest.fixture
def make_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    clients: list[TestClient] = []

    def make(**env: str) -> TestClient:
        monkeypatch.setenv("OVERTURE_AUTH_ENABLED", "true")
        monkeypatch.setenv("OVERTURE_DATA_DIR", str(tmp_path / "data"))
        for k, v in env.items():
            monkeypatch.setenv(f"OVERTURE_{k}", v)
        get_settings.cache_clear()
        get_engine.cache_clear()
        from overture.main import create_app

        c = TestClient(create_app())
        c.__enter__()
        clients.append(c)
        return c

    yield make
    for c in clients:
        c.__exit__(None, None, None)
    get_engine().dispose()
    get_settings.cache_clear()
    get_engine.cache_clear()


def setup_admin(c: TestClient) -> None:
    code = c.app.state.setup_code
    r = c.post(
        "/api/auth/setup",
        json={"username": "Admin", "password": PW, "setup_code": code},
        headers=CSRF,
    )
    assert r.status_code == 201, r.text


def login(c: TestClient, user: str, password: str = PW):  # type: ignore[no-untyped-def]
    return c.post("/api/auth/login", json={"username": user, "password": password}, headers=CSRF)


def add_user(c: TestClient, name: str, role: str = "viewer") -> int:
    r = c.post("/api/users", json={"username": name, "password": PW, "role": role}, headers=CSRF)
    assert r.status_code == 201, r.text
    return int(r.json()["id"])


def test_first_run_setup_needs_the_code_and_works_once(make_client) -> None:  # type: ignore[no-untyped-def]
    c = make_client()
    status = c.get("/api/auth/status").json()
    assert status == {"auth_enabled": True, "setup_required": True, "user": None}

    bad = c.post(
        "/api/auth/setup",
        json={"username": "a", "password": PW, "setup_code": "nope"},
        headers=CSRF,
    )
    assert bad.status_code == 403
    weak = c.post(
        "/api/auth/setup",
        json={"username": "a", "password": "short", "setup_code": c.app.state.setup_code},
        headers=CSRF,
    )
    assert weak.status_code == 422

    setup_admin(c)
    me = c.get("/api/auth/status").json()
    assert me["setup_required"] is False and me["user"]["username"] == "admin"
    assert me["user"]["role"] == "admin"  # signed in by setup, username case-folded
    again = c.post(
        "/api/auth/setup",
        json={"username": "x", "password": PW, "setup_code": "any"},
        headers=CSRF,
    )
    assert again.status_code == 409


def test_api_requires_login_but_health_is_public(make_client) -> None:  # type: ignore[no-untyped-def]
    c = make_client()
    setup_admin(c)
    c.cookies.clear()
    assert c.get("/api/health").status_code == 200
    for path in (
        "/api/tracks",
        "/api/albums",
        "/api/search?q=a",
        "/api/changesets",
        "/api/jobs",
        "/api/users",
        "/api/integrations/navidrome",
        "/api/auth/me",
    ):
        assert c.get(path).status_code == 401, path
    assert c.post("/api/jobs/scan", headers=CSRF).status_code == 401
    assert login(c, "admin").status_code == 200
    assert c.get("/api/tracks").status_code == 200


def test_cookie_flags_logout_and_hashed_storage(make_client) -> None:  # type: ignore[no-untyped-def]
    c = make_client()
    setup_admin(c)
    c.cookies.clear()
    r = login(c, "ADMIN")  # usernames are case-insensitive
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Secure" not in cookie
    token = c.cookies.get("overture_session")
    with get_engine().connect() as conn:
        stored = [row.token_hash for row in conn.execute(select(Session))]
    assert token not in stored and len(stored) >= 1

    assert c.post("/api/auth/logout", headers=CSRF).status_code == 204
    c.cookies.set("overture_session", token)  # replaying the old cookie must fail
    assert c.get("/api/tracks").status_code == 401


def test_secure_flag_follows_https(make_client) -> None:  # type: ignore[no-untyped-def]
    c = make_client()
    setup_admin(c)
    r = c.post(
        "https://testserver/api/auth/login",
        json={"username": "admin", "password": PW},
        headers=CSRF,
    )
    assert "Secure" in r.headers["set-cookie"]


def test_bad_logins_look_identical_and_get_throttled(make_client) -> None:  # type: ignore[no-untyped-def]
    c = make_client()
    setup_admin(c)
    c.cookies.clear()
    wrong_pw = login(c, "admin", "nope-nope-nope")
    no_user = login(c, "ghost", "nope-nope-nope")
    assert (wrong_pw.status_code, wrong_pw.json()) == (no_user.status_code, no_user.json())
    for _ in range(4):  # five failures for "admin" in total
        login(c, "admin", "nope-nope-nope")
    locked = login(c, "admin", PW)  # even the right password is refused while locked
    assert locked.status_code == 429 and int(locked.headers["retry-after"]) > 0
    assert login(c, "someone-else", PW).status_code == 401  # other names unaffected


def test_state_changing_requests_need_the_csrf_header(make_client) -> None:  # type: ignore[no-untyped-def]
    c = make_client()
    setup_admin(c)
    assert c.post("/api/jobs/scan").status_code == 403
    assert c.post("/api/jobs/scan", headers=CSRF).status_code == 202
    assert c.get("/api/jobs").status_code == 200  # reads need no header


def test_viewer_can_read_but_not_write(make_client) -> None:  # type: ignore[no-untyped-def]
    c = make_client()
    setup_admin(c)
    add_user(c, "vera", "viewer")
    c.cookies.clear()
    assert login(c, "vera").status_code == 200
    assert c.get("/api/tracks").status_code == 200
    assert c.get("/api/changesets").status_code == 200
    stage = {"patches": [{"path": "/x", "set": {"title": "t"}}]}
    for method, path, body in (
        ("post", "/api/jobs/scan", None),
        ("post", "/api/changesets", stage),
        ("post", "/api/changesets/1/apply", None),
        ("post", "/api/changesets/1/undo", None),
        ("delete", "/api/changesets/1", None),
        ("post", "/api/jobs/1/cancel", None),
        ("post", "/api/integrations/navidrome/rescan", None),
        ("get", "/api/users", None),
        ("get", "/api/system", None),
        ("get", "/api/settings", None),
        ("post", "/api/duplicates/resolve-all", None),
        ("post", "/api/duplicates/1/resolve", {"keep_id": 1}),
        ("post", "/api/trash/abc/restore", None),
        ("delete", "/api/trash/abc", None),
        ("put", "/api/settings", {"values": {}}),
        ("post", "/api/users", {"username": "x", "password": PW}),
    ):
        r = getattr(c, method)(path, headers=CSRF, **({"json": body} if body else {}))
        assert r.status_code == 403, (method, path, r.status_code)


def test_changing_own_password_signs_out_other_sessions(make_client) -> None:  # type: ignore[no-untyped-def]
    c = make_client()
    setup_admin(c)
    other = TestClient(c.app)
    assert login(other, "admin").status_code == 200
    r = c.post(
        "/api/auth/password",
        headers=CSRF,
        json={"current_password": "wrong-wrong", "new_password": "a brand new one"},
    )
    assert r.status_code == 403
    r = c.post(
        "/api/auth/password", headers=CSRF, json={"current_password": PW, "new_password": "short"}
    )
    assert r.status_code == 422
    r = c.post(
        "/api/auth/password",
        headers=CSRF,
        json={"current_password": PW, "new_password": "a brand new one"},
    )
    assert r.status_code == 204
    assert c.get("/api/tracks").status_code == 200  # this session survives
    assert other.get("/api/tracks").status_code == 401  # the other one does not
    c.cookies.clear()
    assert login(c, "admin", PW).status_code == 401
    assert login(c, "admin", "a brand new one").status_code == 200


def test_user_management_guards(make_client) -> None:  # type: ignore[no-untyped-def]
    c = make_client()
    setup_admin(c)
    admin_id = c.get("/api/auth/me").json()["id"]
    vera = add_user(c, "Vera")
    assert (
        c.post("/api/users", headers=CSRF, json={"username": "vera", "password": PW}).status_code
        == 409
    )
    assert (
        c.post("/api/users", headers=CSRF, json={"username": "x", "password": "short"}).status_code
        == 422
    )
    assert (
        c.post(
            "/api/users", headers=CSRF, json={"username": "x", "password": PW, "role": "root"}
        ).status_code
        == 422
    )
    assert [u["username"] for u in c.get("/api/users").json()] == ["admin", "vera"]

    assert c.delete(f"/api/users/{admin_id}", headers=CSRF).status_code == 400  # not yourself
    assert (
        c.patch(f"/api/users/{admin_id}", headers=CSRF, json={"role": "viewer"}).status_code == 409
    )
    assert c.patch("/api/users/999", headers=CSRF, json={"role": "viewer"}).status_code == 404
    assert c.patch(f"/api/users/{vera}", headers=CSRF, json={"role": "admin"}).status_code == 204
    assert (
        c.patch(f"/api/users/{admin_id}", headers=CSRF, json={"role": "viewer"}).status_code == 204
    )


def test_deleting_or_resetting_a_user_kills_their_sessions(make_client) -> None:  # type: ignore[no-untyped-def]
    c = make_client()
    setup_admin(c)
    vera_id = add_user(c, "vera")
    v = TestClient(c.app)
    login(v, "vera")
    assert v.get("/api/tracks").status_code == 200
    assert (
        c.patch(
            f"/api/users/{vera_id}", headers=CSRF, json={"password": "reset by admin!"}
        ).status_code
        == 204
    )
    assert v.get("/api/tracks").status_code == 401
    login(v, "vera", "reset by admin!")
    assert v.get("/api/tracks").status_code == 200
    assert c.delete(f"/api/users/{vera_id}", headers=CSRF).status_code == 204
    assert v.get("/api/tracks").status_code == 401


def test_expired_sessions_are_rejected(make_client) -> None:  # type: ignore[no-untyped-def]
    c = make_client()
    setup_admin(c)
    assert c.get("/api/tracks").status_code == 200
    with get_engine().begin() as conn:
        conn.execute(update(Session).values(expires_at=datetime(2000, 1, 1)))
    assert c.get("/api/tracks").status_code == 401


def test_admin_from_environment_skips_setup(make_client) -> None:  # type: ignore[no-untyped-def]
    c = make_client(ADMIN_USER="Root", ADMIN_PASSWORD=PW)
    assert c.app.state.setup_code is None
    assert c.get("/api/auth/status").json()["setup_required"] is False
    assert login(c, "root").status_code == 200


def test_security_headers_are_set(make_client) -> None:  # type: ignore[no-untyped-def]
    c = make_client()
    r = c.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]


def test_disabled_auth_means_everyone_is_admin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OVERTURE_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    get_engine.cache_clear()
    from overture.main import create_app

    try:
        with TestClient(create_app()) as c:
            status = c.get("/api/auth/status").json()
            assert status["auth_enabled"] is False and status["user"]["role"] == "admin"
            assert c.get("/api/tracks").status_code == 200
            assert c.post("/api/jobs/scan").status_code == 202  # no CSRF header needed either
            assert login(c, "x").status_code == 409
    finally:
        get_engine().dispose()
        get_settings.cache_clear()
        get_engine.cache_clear()


def test_cli_user_management(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys, io=None
) -> None:  # type: ignore[no-untyped-def]
    import io as iomod

    from overture.cli import main

    monkeypatch.setenv("OVERTURE_DATA_DIR", str(tmp_path / "data"))
    get_settings.cache_clear()
    get_engine.cache_clear()
    try:

        def run(*argv: str, stdin: str = "") -> int:
            monkeypatch.setattr("sys.stdin", iomod.StringIO(stdin))
            return main(list(argv))

        assert run("user", "add", "Ella", "--admin", "--password-stdin", stdin=PW + "\n") == 0
        assert run("user", "add", "ella", "--password-stdin", stdin=PW + "\n") == 1  # duplicate
        assert run("user", "add", "bob", "--password-stdin", stdin="short\n") == 1
        assert run("user", "add", "bob", "--password-stdin", stdin=PW + "\n") == 0
        capsys.readouterr()
        assert run("user", "list") == 0
        assert capsys.readouterr().out.split() == ["bob", "viewer", "ella", "admin"]
        assert run("user", "passwd", "bob", "--password-stdin", stdin="another long one\n") == 0
        assert run("user", "delete", "ella") == 1  # last admin
        assert run("user", "delete", "bob") == 0
        assert run("user", "delete", "ghost") == 1
        assert re.search("no such user", capsys.readouterr().err)
    finally:
        get_engine().dispose()
        get_settings.cache_clear()
        get_engine.cache_clear()


def test_public_posts_need_the_client_header_too(make_client) -> None:  # type: ignore[no-untyped-def]
    """Another website must not be able to sign a visitor in, out or set the server up."""
    c = make_client()
    code = c.app.state.setup_code
    body = {"username": "a", "password": PW, "setup_code": code}
    assert c.post("/api/auth/setup", json=body).status_code == 403
    setup_admin(c)
    assert c.post("/api/auth/login", json={"username": "admin", "password": PW}).status_code == 403
    assert c.post("/api/auth/logout").status_code == 403
    assert c.get("/api/auth/me").status_code == 200  # still signed in


def test_guessing_many_usernames_from_one_client_is_throttled(make_client) -> None:  # type: ignore[no-untyped-def]
    c = make_client()
    setup_admin(c)
    c.cookies.clear()
    codes = [login(c, f"user{i}", "wrong-wrong-wrong").status_code for i in range(32)]
    assert codes[:30] == [401] * 30 and 429 in codes[30:]
    assert login(c, "admin", PW).status_code == 429  # the right password is refused while locked


def test_api_responses_are_not_cacheable_except_artwork(make_client) -> None:  # type: ignore[no-untyped-def]
    c = make_client()
    setup_admin(c)
    assert c.get("/api/tracks").headers["cache-control"] == "no-store"
    assert c.get("/api/auth/status").headers["cache-control"] == "no-store"
    assert c.get("/api/artwork/" + "a" * 40).status_code == 404


def test_usernames_are_unicode_normalized(make_client) -> None:  # type: ignore[no-untyped-def]
    c = make_client()
    setup_admin(c)
    add_user(c, "Ünal")  # precomposed
    dup = c.post(
        "/api/users",
        json={"username": "Ünal", "password": PW},  # U + combining diaeresis
        headers=CSRF,
    )
    assert dup.status_code == 409
    c.cookies.clear()
    assert login(c, "ünal").status_code == 200  # decomposed and lower case: same account
