"""Settings that can be changed on the settings page.

The environment (and .env) stays the baseline; a value saved here is stored in the database and
wins over it, and deleting it returns to the baseline. Only the settings listed in `SPECS` can be
changed, because the rest either cannot change while running (the data folder) or could lock the
administrator out (turning sign-in off). A setting marked `restart` is read once at startup.
"""

from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError
from sqlalchemy import Engine, delete, select
from sqlalchemy.dialects.sqlite import insert

from overture import config
from overture.db.tables import AppSetting


@dataclass(frozen=True)
class Spec:
    key: str
    group: str
    label: str
    help: str
    kind: str  # text | secret | number | bool | lines | choice
    restart: bool = False
    minimum: float | None = None
    optional: bool = False  # an empty value means "not set" (stored as null)
    choices: tuple[tuple[str, str], ...] = ()  # kind "choice": (value, label) pairs


SPECS: tuple[Spec, ...] = (
    Spec(
        "library_roots",
        "Library",
        "Library folders",
        "One folder per line: where the music is.",
        "lines",
        restart=True,
    ),
    Spec(
        "scan_on_startup",
        "Library",
        "Scan at startup",
        "Look for changes when the server starts.",
        "bool",
        restart=True,
    ),
    Spec(
        "scan_workers",
        "Library",
        "Scan workers",
        "Processes reading tags during a scan.",
        "number",
        minimum=1,
    ),
    Spec(
        "full_scan_interval_minutes",
        "Library",
        "Periodic full scan (minutes)",
        "Safety-net scan every N minutes; 0 turns it off.",
        "number",
        restart=True,
        minimum=0,
    ),
    Spec(
        "watch_enabled",
        "Watching",
        "Watch for changes",
        "Pick up edits made outside Overture.",
        "bool",
        restart=True,
    ),
    Spec(
        "watch_force_polling",
        "Watching",
        "Poll instead of file events",
        "Needed on network drives (NFS/SMB) where no events arrive.",
        "bool",
        restart=True,
    ),
    Spec(
        "watch_debounce_seconds",
        "Watching",
        "Wait after a change (seconds)",
        "Let a burst of file changes settle before reading them.",
        "number",
        restart=True,
        minimum=0,
    ),
    Spec(
        "watch_poll_seconds",
        "Watching",
        "Polling interval (seconds)",
        "Only used when polling.",
        "number",
        restart=True,
        minimum=1,
    ),
    Spec(
        "id3_version",
        "Tags",
        "ID3 version for MP3 files",
        "2.3 works in almost every player and keeps a year (more or less); 2.4 allows a full date "
        "and several values per field. Keep leaves each file's tag as it is. Convert files you "
        "already have in Organize.",
        "choice",
        choices=(
            ("keep", "Keep each file's version"),
            ("2.4", "ID3v2.4"),
            ("2.3", "ID3v2.3"),
        ),
    ),
    Spec("read_only", "Safety", "Read-only mode", "Refuse every write to your files.", "bool"),
    Spec(
        "backup_dir",
        "Safety",
        "Backup folder",
        "A copy of each file is kept here just before it is rewritten. Empty turns backups off.",
        "text",
        optional=True,
    ),
    Spec(
        "backup_keep_days",
        "Safety",
        "Keep backups (days)",
        "0 keeps them forever.",
        "number",
        minimum=0,
    ),
    Spec(
        "session_days",
        "Safety",
        "Stay signed in (days)",
        "How long a sign-in lasts.",
        "number",
        minimum=1,
    ),
    Spec(
        "musicbrainz_user_agent",
        "MusicBrainz",
        "Identify as",
        'MusicBrainz requires contact details, e.g. "Overture/0.1 (you@yourdomain.example)".',
        "text",
    ),
    Spec(
        "musicbrainz_cache_days",
        "MusicBrainz",
        "Cache lookups (days)",
        "How long MusicBrainz answers are reused.",
        "number",
        minimum=0,
    ),
    Spec(
        "discogs_token",
        "Discogs",
        "Personal access token",
        "From discogs.com/settings/developers. Lets the Match dialog search Discogs as well as "
        "MusicBrainz. Empty turns it off.",
        "secret",
        optional=True,
    ),
    Spec(
        "acoustid_api_key",
        "AcoustID",
        "Application key",
        "From acoustid.org/new-application. Lets Overture identify songs by how they sound "
        "(needs the fpcalc program from Chromaprint). Empty turns it off.",
        "secret",
        optional=True,
    ),
    Spec(
        "fanart_api_key",
        "Cover art sources",
        "Fanart.tv API key",
        "A personal key from fanart.tv adds their album covers to the cover picker.",
        "secret",
        optional=True,
    ),
    Spec(
        "cover_itunes",
        "Cover art sources",
        "Apple Music covers",
        "Offer covers from the iTunes catalogue when picking a cover (no key needed).",
        "bool",
    ),
    Spec(
        "cover_deezer",
        "Cover art sources",
        "Deezer covers",
        "Offer covers from Deezer when picking a cover (no key needed).",
        "bool",
    ),
    Spec(
        "navidrome_url",
        "Navidrome",
        "Address",
        "e.g. http://navidrome:4533. Empty turns the integration off.",
        "text",
        optional=True,
    ),
    Spec(
        "navidrome_user",
        "Navidrome",
        "User",
        "An administrator is needed to start a scan.",
        "text",
        optional=True,
    ),
    Spec(
        "navidrome_password",
        "Navidrome",
        "Password",
        "Stored in the database; never shown again. Leave blank to keep the current one.",
        "secret",
        optional=True,
    ),
    Spec(
        "rescan_debounce_seconds",
        "Navidrome",
        "Wait before asking for a rescan (seconds)",
        "Several edits in a row cause one rescan.",
        "number",
        minimum=0,
    ),
)
BY_KEY = {s.key: s for s in SPECS}


class SettingError(ValueError):
    def __init__(self, errors: dict[str, str]) -> None:
        super().__init__("; ".join(f"{k}: {m}" for k, m in errors.items()))
        self.errors = errors


_started_with: dict[str, Any] = {}


def _clean(spec: Spec, raw: Any) -> Any:
    """A raw value from the UI as the value to store (None = not set)."""
    if spec.kind == "lines":
        lines = raw if isinstance(raw, list) else str(raw).splitlines()
        return [str(x).strip() for x in lines if str(x).strip()]
    if spec.kind == "bool":
        if not isinstance(raw, bool):
            raise ValueError("must be true or false")
        return raw
    if spec.kind == "number":
        if isinstance(raw, bool) or not isinstance(raw, (int, float)):
            raise ValueError("must be a number")
        if spec.minimum is not None and raw < spec.minimum:
            raise ValueError(f"must be at least {spec.minimum:g}")
        return raw
    text = "" if raw is None else str(raw).strip()
    if not text and spec.optional:
        return None
    return text


def _validate(key: str, stored: Any) -> Any:
    """The typed value the application will see, or a ValueError."""
    spec = BY_KEY[key]
    if spec.kind == "lines" and not stored:
        raise ValueError("at least one folder is needed")
    if key == "musicbrainz_user_agent" and not stored:
        raise ValueError("cannot be empty")
    try:
        return getattr(config.Settings(**{key: stored}), key)
    except ValidationError as exc:
        raise ValueError(exc.errors()[0]["msg"]) from None


def load(engine: Engine) -> None:
    """Read the saved settings into the running configuration (at startup)."""
    with engine.connect() as conn:
        rows = {
            k: v for k, v in conn.execute(select(AppSetting.key, AppSetting.value)) if k in BY_KEY
        }
    typed = {}
    for key, stored in rows.items():
        try:
            typed[key] = _validate(key, stored)
        except ValueError:
            continue  # a bad saved value must not stop the server; the baseline applies
    config.set_overrides(typed)
    _started_with.clear()
    _started_with.update({s.key: _comparable(getattr(config.get_settings(), s.key)) for s in SPECS})


def _comparable(value: Any) -> Any:
    return (
        [str(v) for v in value]
        if isinstance(value, list)
        else (str(value) if hasattr(value, "parts") else value)
    )


def save(engine: Engine, changes: dict[str, Any]) -> None:
    """Apply changes: a value saves it, None returns the setting to its environment/default.
    A blank password is ignored (the stored one is kept). All or nothing."""
    errors: dict[str, str] = {}
    store: dict[str, Any] = {}
    reset: list[str] = []
    for key, raw in changes.items():
        spec = BY_KEY.get(key)
        if spec is None:
            errors[key] = "this setting cannot be changed here"
            continue
        if raw is None:
            reset.append(key)
            continue
        if spec.kind == "secret" and raw == "":
            continue
        try:
            stored = _clean(spec, raw)
            _validate(key, stored)
            store[key] = stored
        except ValueError as exc:
            errors[key] = str(exc)
    if errors:
        raise SettingError(errors)

    with engine.begin() as conn:
        if reset:
            conn.execute(delete(AppSetting).where(AppSetting.key.in_(reset)))
        for key, stored in store.items():
            stmt = insert(AppSetting).values(key=key, value=stored)
            conn.execute(
                stmt.on_conflict_do_update(
                    index_elements=["key"], set_={"value": stmt.excluded.value}
                )
            )
    started = dict(_started_with)
    load(engine)
    _started_with.update(
        started
    )  # "needs a restart" is measured against what the server started with


@dataclass
class SettingView:
    spec: Spec
    value: Any  # None for secrets
    is_set: bool  # secrets: whether a value exists
    source: str  # saved | environment | default
    default: Any
    pending_restart: bool


def describe() -> list[SettingView]:
    env = config.env_settings()
    saved = config.saved_overrides()
    effective = config.get_settings()
    out = []
    for spec in SPECS:
        value = getattr(effective, spec.key)
        shown = (
            [str(v) for v in value]
            if spec.kind == "lines"
            else (str(value) if hasattr(value, "parts") else value)
        )
        source = (
            "saved"
            if spec.key in saved
            else "environment"
            if spec.key in env.model_fields_set
            else "default"
        )
        default = config.Settings.model_fields[spec.key].default
        secret = spec.kind == "secret"
        out.append(
            SettingView(
                spec=spec,
                value=None if secret else shown,
                is_set=bool(value),
                source=source,
                default=None
                if secret
                else ([str(v) for v in default] if isinstance(default, list) else default),
                pending_restart=spec.restart and _started_with.get(spec.key) != _comparable(value),
            )
        )
    return out
