from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OVERTURE_", env_file=".env", extra="ignore")

    # NoDecode: the env value is comma-separated, not JSON (see _split_roots).
    library_roots: Annotated[list[Path], NoDecode] = [Path("/music")]
    data_dir: Path = Path("data")
    read_only: bool = False
    # Hard-link (or copy) each file here just before it is rewritten; see changes/backup.py.
    backup_dir: Path | None = None
    backup_keep_days: int = 30  # 0 keeps backups forever
    # The ID3 version written to MP3 files: "keep" leaves a tag in the version it has (new tags get
    # 2.4); "2.3" or "2.4" rewrites every tag Overture edits in that version.
    id3_version: Literal["keep", "2.3", "2.4"] = "keep"

    # Where removed duplicates go until the trash is emptied. Default: <data_dir>/trash.
    trash_dir: Path | None = None

    # Authentication. Disable only behind a reverse proxy or on a trusted network.
    auth_enabled: bool = True
    session_days: int = 30
    cookie_secure: bool | None = None  # None: Secure when the request arrived over HTTPS
    admin_user: str | None = None  # optional: create this admin on first start
    admin_password: str | None = None

    web_dir: Path = Path("web")  # the UI; served at / when it contains index.html

    # MusicBrainz asks every client to identify itself with contact details, e.g.
    # "Overture/0.1 (you@example.com)". Lookups are refused until this is set.
    musicbrainz_user_agent: str = "Overture/0.1"
    musicbrainz_base_url: str = "https://musicbrainz.org/ws/2"
    musicbrainz_cache_days: int = 14

    # Other sources (all optional; each is switched on by its key, or by its flag for the ones
    # that need none). See docs/integrations.md.
    discogs_token: str | None = None  # a personal access token from discogs.com/settings/developers
    acoustid_api_key: str | None = None  # an application key from acoustid.org/new-application
    fanart_api_key: str | None = None  # a personal API key from fanart.tv
    cover_itunes: bool = True  # offer Apple Music (iTunes) covers when picking a cover
    cover_deezer: bool = True  # offer Deezer covers when picking a cover

    log_level: str = "INFO"

    # A public demo with a made-up library (see overture/demo): wiped and created at start, reset
    # every `demo_reset_minutes` (0: never), MusicBrainz and cover sources replaced by stand-ins.
    demo: bool = False
    demo_reset_minutes: int = 60

    scan_workers: int = 4

    # Filesystem watcher (picks up edits made outside Overture)
    watch_enabled: bool = True
    watch_debounce_seconds: float = 2.0
    watch_force_polling: bool = False  # needed on NFS/SMB mounts, where no events arrive
    watch_poll_seconds: float = 30.0  # only used when polling
    scan_on_startup: bool = True
    full_scan_interval_minutes: int = 0  # safety-net scan; 0 = off

    @field_validator("library_roots", mode="before")
    @classmethod
    def _split_roots(cls, v: object) -> object:
        if isinstance(v, str):
            return [Path(p.strip()) for p in v.split(",") if p.strip()]
        return v

    @field_validator("backup_dir", "trash_dir", mode="before")
    @classmethod
    def _empty_backup(cls, v: object) -> object:
        return None if v == "" else v

    @property
    def trash_path(self) -> Path:
        return self.trash_dir or self.data_dir / "trash"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "overture.db"


# Values saved from the settings page (see runtime_settings.py); they win over the environment.
_overrides: dict[str, Any] = {}


def set_overrides(values: dict[str, Any]) -> None:
    """Replace the saved overrides (already validated) and rebuild the cached settings."""
    _overrides.clear()
    _overrides.update(values)
    get_settings.cache_clear()


def saved_overrides() -> dict[str, Any]:
    return dict(_overrides)


@lru_cache
def get_settings() -> Settings:
    settings = env_settings()
    return settings.model_copy(update=_overrides) if _overrides else settings


def env_settings() -> Settings:
    """Settings from the environment and .env only, without anything saved in the database."""
    return Settings()
