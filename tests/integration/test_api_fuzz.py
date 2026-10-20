"""Throw garbage at every endpoint: the answer may be an error, but never a crash (HTTP 5xx)."""

import os
import random
import re
from pathlib import Path
from urllib.parse import quote

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from overture.config import get_settings
from overture.db.engine import get_engine
from overture.library.scanner import scan
from overture.main import create_app
from tests.conftest import Library

JUNK_STRINGS = [
    "",
    " ",
    "0",
    "-1",
    "x",
    "99999999999999999999",
    "null",
    "true",
    "[]",
    "{}",
    "' OR 1=1 --",
    '"; DROP TABLE tracks; --',
    "../../etc/passwd",
    "a" * 5000,
    "é日本😀",
    "\x00",
    "%00",
    "{{7*7}}",
    "year:abc",
    "has:",
    "-",
    "artist:",
    '"unterminated',
    "\\",
    "*",
    "NEAR(",
    "a" * 40,
]
JUNK_VALUES: list[object] = [
    None,
    True,
    False,
    0,
    -1,
    2**70,
    1.5,
    "",
    "x",
    [],
    {},
    [1, "a", None],
    {"a": {"b": [1]}},
    "x" * 3000,
    ["a"] * 200,
]


def junk_body(rng: random.Random, depth: int = 0) -> object:
    kind = rng.random()
    if kind < 0.35 or depth > 2:
        return rng.choice(JUNK_VALUES)
    if kind < 0.55:
        return [junk_body(rng, depth + 1) for _ in range(rng.randint(0, 3))]
    keys = [
        "ids",
        "params",
        "patches",
        "path",
        "set",
        "clear",
        "fields",
        "template",
        "pattern",
        "find",
        "replace",
        "field",
        "regex",
        "move",
        "label",
        "username",
        "password",
        "role",
        "check",
        "severity",
        "album_key",
        "release_id",
        "setup_code",
        "current_password",
        "new_password",
    ]
    return {rng.choice(keys): junk_body(rng, depth + 1) for _ in range(rng.randint(0, 4))}


@pytest.fixture
def seeded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    monkeypatch.setenv("OVERTURE_DATA_DIR", str(tmp_path / "data"))
    lib = Library(tmp_path / "music")
    for i in range(3):
        lib.add(f"A/{i}.flac", title=f"S{i}", artists=["X"], album="LP", track_number=i + 1)
    monkeypatch.setenv("OVERTURE_LIBRARY_ROOTS", str(lib.root))
    get_settings.cache_clear()
    get_engine.cache_clear()
    with TestClient(create_app(), raise_server_exceptions=False) as client:
        scan(get_engine(), [lib.root])
        yield client
    get_engine().dispose()
    get_settings.cache_clear()
    get_engine.cache_clear()


def routes() -> list[tuple[str, str]]:
    app = create_app()
    out = []
    for included in app.routes:
        router = getattr(included, "original_router", None)
        if router is None:
            continue
        for route in router.routes:
            if isinstance(route, APIRoute):
                for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
                    out.append((method, included.include_context.prefix + route.path))  # type: ignore[attr-defined]
    return out


# Streaming and slow-by-design endpoints are exercised by their own tests.
SKIP = {
    "/api/jobs/{job_id}/events",
    "/api/enrich/candidates",
    "/api/enrich/stage",
    "/api/enrich/preview",
}


@pytest.mark.parametrize("seed", range(int(os.environ.get("OVERTURE_FUZZ_SEEDS", "4"))))
def test_no_endpoint_answers_with_a_server_error(seeded: TestClient, seed: int) -> None:
    rng = random.Random(seed)
    failures = []
    for method, template in routes():
        if template in SKIP:
            continue
        for _ in range(12):
            path = re.sub(
                r"\{[^}]+\}",
                lambda m: quote(str(rng.choice(JUNK_STRINGS + ["1", "2", "3"])), safe=""),
                template,
            )
            params = {
                rng.choice(
                    [
                        "q",
                        "cursor",
                        "limit",
                        "sort",
                        "dir",
                        "ids",
                        "album_key",
                        "size",
                        "after",
                        "status",
                        "check",
                        "severity",
                        "full",
                        "dismissed",
                        "active",
                        "before_id",
                        "max_px",
                        "jpeg",
                        "folder",
                        "artist_key",
                    ]
                ): rng.choice(JUNK_STRINGS)
                for _ in range(rng.randint(0, 3))
            }
            kwargs: dict[str, object] = {"params": params, "headers": {"x-overture-client": "1"}}
            if method in {"POST", "PUT", "PATCH", "DELETE"}:
                if rng.random() < 0.8:
                    kwargs["json"] = junk_body(rng)
                else:
                    kwargs["content"] = rng.choice([b"", b"\xff\xfe", b"{not json", b"x" * 1000])
            response = seeded.request(method, path, **kwargs)  # type: ignore[arg-type]
            if response.status_code >= 500:
                failures.append(
                    (
                        method,
                        path,
                        params,
                        kwargs.get("json"),
                        response.status_code,
                        response.text[:200],
                    )
                )
    signatures = sorted({(f[0], re.sub(r"/[^/]*$", "/…", f[1].split("?")[0])) for f in failures})
    assert not failures, f"{signatures}\n" + "\n".join(map(str, failures[:3]))
