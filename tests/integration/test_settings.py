from fastapi.testclient import TestClient

from overture.config import get_settings
from overture.db.engine import get_engine


def by_key(client: TestClient) -> dict[str, dict]:
    return {s["key"]: s for s in client.get("/api/settings").json()}


def put(client: TestClient, **values: object):  # type: ignore[no-untyped-def]
    return client.put("/api/settings", json={"values": values})


def test_saved_values_apply_immediately_and_can_be_reset(client: TestClient) -> None:
    before = by_key(client)["scan_workers"]
    assert before["source"] == "default" and before["restart"] is False

    r = put(
        client,
        scan_workers=2,
        read_only=True,
        musicbrainz_user_agent="Overture/0.1 (me@example.org)",
    )
    assert r.status_code == 200
    now = {s["key"]: s for s in r.json()}
    assert now["scan_workers"]["value"] == 2 and now["scan_workers"]["source"] == "saved"
    assert get_settings().scan_workers == 2 and get_settings().read_only is True
    assert client.get("/api/health").json()["read_only"] is True

    r = put(client, scan_workers=None, read_only=None)
    assert get_settings().scan_workers == before["value"] and get_settings().read_only is False
    assert {s["key"]: s["source"] for s in r.json()}["scan_workers"] == "default"


def test_invalid_values_change_nothing(client: TestClient) -> None:
    r = put(client, scan_workers=0, session_days="soon", nope=1, backup_keep_days=3)
    assert r.status_code == 422
    detail = r.json()["detail"]
    assert set(detail) == {"scan_workers", "session_days", "nope"}
    assert by_key(client)["backup_keep_days"]["source"] == "default"  # all or nothing
    assert put(client, library_roots=[]).status_code == 422
    assert put(client, musicbrainz_user_agent="").status_code == 422


def test_restart_only_settings_are_flagged_until_restart(client: TestClient) -> None:
    assert by_key(client)["full_scan_interval_minutes"]["pending_restart"] is False
    flags = {
        s["key"]: s["pending_restart"] for s in put(client, full_scan_interval_minutes=30).json()
    }
    assert flags["full_scan_interval_minutes"] is True
    assert flags["scan_workers"] is False


def test_password_is_never_returned_and_blank_keeps_it(client: TestClient) -> None:
    r = put(
        client,
        navidrome_url="http://nd.example",
        navidrome_user="u",
        navidrome_password="hunter2-secret",
    )
    assert "hunter2-secret" not in r.text
    row = {s["key"]: s for s in r.json()}["navidrome_password"]
    assert row["value"] is None and row["is_set"] is True
    put(client, navidrome_password="")
    assert get_settings().navidrome_password == "hunter2-secret"
    assert client.get("/api/integrations/navidrome").json()["configured"] is True
    put(client, navidrome_url="")  # empty = not set
    assert client.get("/api/integrations/navidrome").json()["configured"] is False


def test_saved_values_survive_a_restart(client: TestClient) -> None:
    put(client, backup_keep_days=9, library_roots=["/a", "/b"])
    get_engine().dispose()
    get_engine.cache_clear()
    get_settings.cache_clear()
    get_engine()  # loads the saved settings again
    assert get_settings().backup_keep_days == 9
    assert [str(p) for p in get_settings().library_roots] == ["/a", "/b"]
    assert by_key(client)["library_roots"]["pending_restart"] is False
