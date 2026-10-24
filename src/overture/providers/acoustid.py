"""Identify a song by how it sounds: Chromaprint's `fpcalc` makes a fingerprint, AcoustID answers
with the recordings (and the releases they appear on) that share it.

Needs the `fpcalc` program (package `libchromaprint-tools`, or `chromaprint` on Homebrew) and an
application key from acoustid.org. AcoustID allows three requests a second."""

import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from overture.providers.base import ProviderError
from overture.providers.ratelimit import RateLimiter

BASE_URL = "https://api.acoustid.org/v2"
ACOUSTID = RateLimiter(0.35)
MIN_SCORE = 0.5  # AcoustID's own 0-1 confidence; below this a result is more noise than answer


def fpcalc_path() -> str | None:
    return shutil.which("fpcalc")


@dataclass
class ReleaseRef:
    id: str
    title: str
    date: str | None = None
    country: str | None = None
    track_count: int | None = None


@dataclass
class Identification:
    score: float
    recording_id: str
    title: str
    artists: list[str]
    releases: list[ReleaseRef] = field(default_factory=list)


def fingerprint(path: Path, *, run: Any = subprocess.run) -> tuple[int, str]:
    """(duration in seconds, fingerprint) of an audio file, via fpcalc."""
    exe = fpcalc_path()
    if exe is None:
        raise ProviderError(
            "fpcalc (Chromaprint) is not installed, so songs cannot be fingerprinted. "
            "Install libchromaprint-tools (Debian/Ubuntu) or chromaprint (Homebrew)."
        )
    try:
        done = run([exe, "-json", str(path)], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError) as exc:
        raise ProviderError(f"fpcalc failed: {type(exc).__name__}") from None
    if done.returncode != 0:
        raise ProviderError(f"fpcalc could not read {path.name}")
    try:
        out = json.loads(done.stdout)
        return int(round(float(out["duration"]))), str(out["fingerprint"])
    except (ValueError, KeyError, TypeError):
        raise ProviderError(f"fpcalc gave no fingerprint for {path.name}") from None


class AcoustIdClient:
    def __init__(
        self,
        api_key: str,
        user_agent: str,
        *,
        base_url: str = BASE_URL,
        limiter: RateLimiter = ACOUSTID,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 20.0,
    ) -> None:
        self._key = api_key
        self._limiter = limiter
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            headers={"User-Agent": user_agent},
            transport=transport,
            timeout=timeout,
        )

    def close(self) -> None:
        self._http.close()

    def lookup(self, duration: int, fp: str) -> list[Identification]:
        """The recordings AcoustID knows for a fingerprint, best score first."""
        self._limiter.wait()
        try:
            response = self._http.post(
                "/lookup",
                data={
                    "client": self._key,
                    "duration": str(duration),
                    "fingerprint": fp,
                    "meta": "recordings releases releasegroups compress",
                    "format": "json",
                },
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"AcoustID is unreachable ({type(exc).__name__})") from None
        if response.status_code in (400, 401):
            raise ProviderError("AcoustID refused the application key: check it under Settings")
        if response.status_code == 429:
            raise ProviderError("AcoustID is rate limiting us; try again in a minute")
        if response.status_code >= 400:
            raise ProviderError(f"AcoustID answered HTTP {response.status_code}")
        try:
            body = response.json()
        except ValueError:
            raise ProviderError("AcoustID sent something that is not JSON") from None
        if body.get("status") != "ok":
            message = (body.get("error") or {}).get("message", "unknown error")
            raise ProviderError(f"AcoustID: {message}")
        out: list[Identification] = []
        for result in body.get("results", []):
            score = float(result.get("score") or 0)
            if score < MIN_SCORE:
                continue
            for rec in result.get("recordings", []):
                releases = [
                    ReleaseRef(
                        id=r["id"],
                        title=r.get("title") or "",
                        date=_date(r.get("date")),
                        country=r.get("country"),
                        track_count=(r.get("medium_count") or None) and r.get("track_count"),
                    )
                    for rg in rec.get("releasegroups", [])
                    for r in rg.get("releases", [])
                ]
                out.append(
                    Identification(
                        score=score,
                        recording_id=rec["id"],
                        title=rec.get("title") or "",
                        artists=[a["name"] for a in rec.get("artists", []) if a.get("name")],
                        releases=releases[:5],
                    )
                )
        out.sort(key=lambda i: -i.score)
        return out


def _date(raw: Any) -> str | None:
    if isinstance(raw, dict) and raw.get("year"):
        parts = [raw.get("year"), raw.get("month"), raw.get("day")]
        return "-".join(f"{int(p):02d}" if i else str(p) for i, p in enumerate(parts) if p)
    return raw if isinstance(raw, str) else None
