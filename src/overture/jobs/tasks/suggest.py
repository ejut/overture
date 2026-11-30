"""Background task: look up MusicBrainz suggestions for albums without a release id."""

from datetime import timedelta
from typing import Any

from overture.jobs.workers import JobContext
from overture.providers.bulk import suggest_albums
from overture.providers.cache import ResponseCache
from overture.providers.enrich import require_identity
from overture.providers.musicbrainz import MusicBrainzClient


def run(ctx: JobContext, params: dict[str, Any]) -> dict[str, Any]:
    settings = ctx.settings
    client: MusicBrainzClient
    if settings.demo:
        from overture.demo.providers import DemoMusicBrainz

        client = DemoMusicBrainz()  # type: ignore[assignment]
    else:
        require_identity(settings)
        client = MusicBrainzClient(
            settings.musicbrainz_user_agent,
            base_url=settings.musicbrainz_base_url,
            cache=ResponseCache(ctx.engine, timedelta(days=settings.musicbrainz_cache_days)),
        )
    try:
        result = suggest_albums(
            ctx.engine, client, on_progress=ctx.progress, retry=bool(params.get("retry"))
        )
    finally:
        client.close()
    return {
        "albums": result.albums,
        "suggested": result.suggested,
        "unclear": result.unclear,
        "not_found": result.not_found,
    }
