from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import Engine

from overture import runtime_settings as rs
from overture.api.deps import current_user, engine_dep

router = APIRouter(tags=["settings"], dependencies=[Depends(current_user)])


class SettingOut(BaseModel):
    key: str
    group: str
    label: str
    help: str
    kind: str  # text | secret | number | bool | lines | choice
    value: Any  # the current value; null for a password (see `is_set`)
    is_set: bool
    source: str  # saved | environment | default
    default: Any
    restart: bool  # only read at startup
    pending_restart: bool  # saved, but the running server still uses the old value
    minimum: float | None
    optional: bool
    choices: list[tuple[str, str]]  # kind "choice": (value, label)


class SettingsIn(BaseModel):
    values: dict[str, Any]


def _out() -> list[SettingOut]:
    return [
        SettingOut(
            key=v.spec.key,
            group=v.spec.group,
            label=v.spec.label,
            help=v.spec.help,
            kind=v.spec.kind,
            value=v.value,
            is_set=v.is_set,
            source=v.source,
            default=v.default,
            restart=v.spec.restart,
            pending_restart=v.pending_restart,
            minimum=v.spec.minimum,
            optional=v.spec.optional,
            choices=list(v.spec.choices),
        )
        for v in rs.describe()
    ]


@router.get("/settings", response_model=list[SettingOut])
def get_settings_list() -> list[SettingOut]:
    """The settings that can be changed here, with their current value and where it comes from
    (administrators only). Passwords are never returned."""
    return _out()


@router.put("/settings", response_model=list[SettingOut])
def save_settings(body: SettingsIn, engine: Engine = Depends(engine_dep)) -> list[SettingOut]:
    """Save changed settings; they win over the environment. A `null` value returns that setting
    to its environment or default value, and a blank password keeps the stored one. All or
    nothing: any invalid value refuses the whole request (422, one message per setting)."""
    try:
        rs.save(engine, body.values)
    except rs.SettingError as exc:
        raise HTTPException(422, exc.errors) from exc
    return _out()
