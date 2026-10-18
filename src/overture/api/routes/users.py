from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import Engine

from overture.api.deps import engine_dep, require_admin
from overture.security import auth, passwords

router = APIRouter(prefix="/users", tags=["users"], dependencies=[Depends(require_admin)])


class UserRow(BaseModel):
    id: int
    username: str
    role: str
    created_at: datetime


class NewUser(BaseModel):
    username: str
    password: str
    role: str = "viewer"


class UserPatch(BaseModel):
    role: str | None = None
    password: str | None = None


_STATUS: dict[type[Exception], int] = {
    auth.UsernameTakenError: 409,
    auth.LastAdminError: 409,
    auth.NotFoundError: 404,
    passwords.WeakPasswordError: 422,
    auth.AuthError: 422,
}


def _http(exc: Exception) -> HTTPException:
    for kind, code in _STATUS.items():
        if isinstance(exc, kind):
            return HTTPException(code, str(exc))
    raise exc


@router.get("", response_model=list[UserRow])
def list_users(engine: Engine = Depends(engine_dep)) -> list[UserRow]:
    """All users."""
    return [UserRow(**r._mapping) for r in auth.list_users(engine)]


@router.post("", response_model=UserRow, status_code=201)
def create_user(body: NewUser, engine: Engine = Depends(engine_dep)) -> UserRow:
    """Create a user (password 8+ characters, role admin or viewer)."""
    try:
        user = auth.create_user(engine, body.username, body.password, body.role)
    except (auth.AuthError, passwords.WeakPasswordError) as exc:
        raise _http(exc) from exc
    row = next(r for r in auth.list_users(engine) if r.id == user.id)
    return UserRow(**row._mapping)


@router.patch("/{user_id}", status_code=204)
def update_user(
    user_id: int,
    body: UserPatch,
    me: auth.AuthUser = Depends(require_admin),
    engine: Engine = Depends(engine_dep),
) -> None:
    """Change a role and/or reset a password (which signs that user out everywhere)."""
    try:
        if body.role is not None:
            auth.set_role(engine, user_id, body.role)
        if body.password is not None:
            auth.set_password(engine, user_id, body.password)
    except (auth.AuthError, passwords.WeakPasswordError) as exc:
        raise _http(exc) from exc


@router.delete("/{user_id}", status_code=204)
def delete_user(
    user_id: int,
    me: auth.AuthUser = Depends(require_admin),
    engine: Engine = Depends(engine_dep),
) -> None:
    """Delete a user and their sessions. You cannot delete yourself or the last administrator."""
    if user_id == me.id:
        raise HTTPException(400, "you cannot delete your own account")
    try:
        auth.delete_user(engine, user_id)
    except auth.AuthError as exc:
        raise _http(exc) from exc
