from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="OVERTURE_", env_file=".env", extra="ignore")

    # NoDecode: the env value is comma-separated, not JSON (see _split_roots).
    library_roots: Annotated[list[Path], NoDecode] = [Path("/music")]
    data_dir: Path = Path("data")
    read_only: bool = False
    backup_dir: Path | None = None

    navidrome_url: str | None = None
    navidrome_user: str | None = None
    navidrome_password: str | None = None

    musicbrainz_user_agent: str = "Overture/0.1"

    scan_workers: int = 4
    rescan_debounce_seconds: float = 5.0

    @field_validator("library_roots", mode="before")
    @classmethod
    def _split_roots(cls, v: object) -> object:
        if isinstance(v, str):
            return [Path(p.strip()) for p in v.split(",") if p.strip()]
        return v

    @field_validator("backup_dir", mode="before")
    @classmethod
    def _empty_backup(cls, v: object) -> object:
        return None if v == "" else v

    @property
    def db_path(self) -> Path:
        return self.data_dir / "overture.db"


@lru_cache
def get_settings() -> Settings:
    return Settings()
