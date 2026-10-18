"""Path sandboxing: every user-supplied path must resolve inside a library root."""

from pathlib import Path


class PathOutsideRootError(ValueError):
    pass


def resolve_in_roots(path: str | Path, roots: list[Path]) -> Path:
    resolved = Path(path).resolve()
    for root in roots:
        if resolved.is_relative_to(root.resolve()):
            return resolved
    raise PathOutsideRootError(f"{path} is outside the configured library roots")
