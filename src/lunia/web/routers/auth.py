from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from starlette.requests import HTTPConnection

from ..auth import COOKIE, REMEMBER, Auth, AuthError

router = APIRouter(prefix="/auth", tags=["Auth"])


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: SecretStr = Field(min_length=1, max_length=1024)
    remember: bool = False


class ChangePassword(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: SecretStr = Field(min_length=1, max_length=1024)
    new_password: SecretStr = Field(min_length=1, max_length=1024)


class Session(BaseModel):
    authenticated: bool


def token(request: HTTPConnection) -> str:
    return request.cookies.get(COOKIE, "")


def require_admin(request: HTTPConnection) -> None:
    if not request.app.state.auth.valid(token(request)):
        raise AuthError(401, "unauthorized", "请先登录")


@router.get("/session")
def session(request: Request) -> Session:
    return Session(authenticated=request.app.state.auth.valid(token(request)))


@router.post("/login")
def login(body: Login, request: Request, response: Response) -> Session:
    auth: Auth = request.app.state.auth
    value = auth.authenticate(
        body.password.get_secret_value(),
        remember=body.remember,
        previous=token(request),
    )
    response.set_cookie(
        COOKIE,
        value,
        max_age=REMEMBER if body.remember else None,
        httponly=True,
        secure=request.url.scheme == "https",
        samesite="strict",
        path="/api/v1",
    )
    return Session(authenticated=True)


@router.post("/logout", status_code=204)
def logout(request: Request, response: Response) -> None:
    request.app.state.auth.revoke(token(request))
    response.delete_cookie(COOKIE, path="/api/v1")


@router.post("/password", status_code=204)
def password(body: ChangePassword, request: Request, response: Response) -> None:
    request.app.state.auth.authenticate(
        body.current_password.get_secret_value(),
        new_password=body.new_password.get_secret_value(),
        previous=token(request),
    )
    response.delete_cookie(COOKIE, path="/api/v1")
