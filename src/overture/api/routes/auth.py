import hmac

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import Engine

from overture.api.deps import current_user, engine_dep, require_client_header, settings_dep
from overture.config import Settings
from overture.security import auth, passwords
from overture.security.throttle import LoginThrottle

router = APIRouter(prefix="/auth", tags=["auth"])


class UserOut(BaseModel):
    id: int
    username: str


class AuthStatus(BaseModel):
    auth_enabled: bool
    setup_required: bool
    user: UserOut | None
    demo: bool = False  # a public demo with a made-up library (the UI shows a banner)


class Credentials(BaseModel):
    username: str
    password: str


class SetupIn(Credentials):
    setup_code: str


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


def _out(user: auth.AuthUser) -> UserOut:
    return UserOut(id=user.id, username=user.username)


def _client(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _login(
    response: Response, request: Request, engine: Engine, settings: Settings, user: auth.AuthUser
) -> None:
    token = auth.start_session(engine, user.id, settings.session_days)
    secure = settings.cookie_secure
    if secure is None:
        secure = request.url.scheme == "https"
    response.set_cookie(
        auth.COOKIE,
        token,
        max_age=settings.session_days * 86400,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )


@router.get("/status", response_model=AuthStatus)
def status(
    request: Request,
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
) -> AuthStatus:
    """Public: lets the UI decide between setup, login and the app."""
    if not settings.auth_enabled:
        return AuthStatus(
            auth_enabled=False,
            setup_required=False,
            user=_out(auth.LOCAL_USER),
            demo=settings.demo,
        )
    token = request.cookies.get(auth.COOKIE)
    user = auth.user_for_token(engine, token, settings.session_days) if token else None
    return AuthStatus(
        auth_enabled=True,
        setup_required=not auth.has_users(engine),
        user=_out(user) if user else None,
        demo=settings.demo,
    )


@router.post(
    "/setup", response_model=UserOut, status_code=201, dependencies=[Depends(require_client_header)]
)
def setup(
    body: SetupIn,
    request: Request,
    response: Response,
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
) -> UserOut:
    """Create the first user. Needs the one-time code printed in the server log."""
    code: str | None = getattr(request.app.state, "setup_code", None)
    if not settings.auth_enabled or auth.has_users(engine) or code is None:
        raise HTTPException(409, "setup is already complete")
    if not hmac.compare_digest(body.setup_code.strip(), code):
        raise HTTPException(403, "wrong setup code (see the server log)")
    try:
        user = auth.create_first_user(engine, body.username, body.password)
    except (auth.AuthError, passwords.WeakPasswordError) as exc:
        raise HTTPException(422, str(exc)) from exc
    request.app.state.setup_code = None
    _login(response, request, engine, settings, user)
    return _out(user)


@router.post("/login", response_model=UserOut, dependencies=[Depends(require_client_header)])
def login(
    body: Credentials,
    request: Request,
    response: Response,
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
) -> UserOut:
    """Sign in; sets the session cookie. Failed attempts are throttled (HTTP 429)."""
    if not settings.auth_enabled:
        raise HTTPException(409, "authentication is disabled")
    throttle: LoginThrottle = request.app.state.login_throttle
    per_client: LoginThrottle = request.app.state.client_throttle
    client, name = _client(request), auth.normalize_throttle_key(body.username)
    # Two limits: per (client, username), and per client over every username, which stops a
    # guesser from dodging the first by trying a different name each time (and from burning
    # CPU on password hashing).
    wait = max(throttle.retry_after(client, name), per_client.retry_after(client, "*"))
    if wait:
        raise HTTPException(429, "too many failed attempts", headers={"Retry-After": str(wait)})
    user = auth.authenticate(engine, body.username, body.password)
    if user is None:
        throttle.failure(client, name)
        per_client.failure(client, "*")
        raise HTTPException(401, "wrong username or password")
    throttle.success(client, name)
    _login(response, request, engine, settings, user)
    return _out(user)


@router.post("/logout", status_code=204, dependencies=[Depends(require_client_header)])
def logout(request: Request, response: Response, engine: Engine = Depends(engine_dep)) -> None:
    """End the current session."""
    token = request.cookies.get(auth.COOKIE)
    if token:
        auth.end_session(engine, token)
    response.delete_cookie(auth.COOKIE, path="/")


@router.get("/me", response_model=UserOut)
def me(user: auth.AuthUser = Depends(current_user)) -> UserOut:
    """The signed-in user."""
    return _out(user)


@router.post("/password", status_code=204)
def change_password(
    body: PasswordIn,
    request: Request,
    user: auth.AuthUser = Depends(current_user),
    engine: Engine = Depends(engine_dep),
    settings: Settings = Depends(settings_dep),
) -> None:
    """Change your own password; your other sessions are signed out."""
    if not settings.auth_enabled:
        raise HTTPException(409, "authentication is disabled")
    try:
        ok = auth.change_own_password(
            engine,
            user,
            body.current_password,
            body.new_password,
            keep_token=request.cookies.get(auth.COOKIE),
        )
    except passwords.WeakPasswordError as exc:
        raise HTTPException(422, str(exc)) from exc
    if not ok:
        raise HTTPException(403, "current password is wrong")
