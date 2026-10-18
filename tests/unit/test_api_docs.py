import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def load_generator():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "gen_api_docs", ROOT / "scripts" / "gen_api_docs.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_api_docs_are_up_to_date() -> None:
    """Fails after changing a route: run `python scripts/gen_api_docs.py` and commit docs/api.md."""
    assert (ROOT / "docs" / "api.md").read_text() == load_generator().render()


def test_every_state_changing_route_requires_at_least_a_session_and_most_an_admin() -> None:
    rows = [
        line.split("|") for line in load_generator().render().splitlines() if line.startswith("| ")
    ]
    public = {(r[1].strip(), r[2].strip("` ")) for r in rows if r[3].strip() == "public"}
    # the only routes reachable without logging in
    assert public == {
        ("GET", "/api/health"),
        ("GET", "/api/auth/status"),
        ("POST", "/api/auth/login"),
        ("POST", "/api/auth/logout"),
        ("POST", "/api/auth/setup"),
    }
    for r in rows[2:]:
        method, path, access = r[1].strip(), r[2].strip("` "), r[3].strip()
        if method in {"POST", "PATCH", "DELETE"} and access == "user":
            assert (
                path == "/api/auth/password"
            )  # changing your own password is the one user-level write
