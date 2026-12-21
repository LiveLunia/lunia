from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.requests import HTTPConnection

from lunia.application import Application
from lunia.local import initialize_prompts
from lunia.paths import Home, web_assets

from .auth import Auth, AuthError
from .config import Settings
from .routers import auth, config, observations, runtime, system


class Error(BaseModel):
    code: str
    message: str


def trusted(request: HTTPConnection) -> bool:
    host = request.headers.get("host", "")
    scheme = "https" if request.url.scheme in ("https", "wss") else "http"
    origin = request.headers.get("origin")
    if request.url.hostname not in {"localhost", "127.0.0.1", "::1"}:
        return False
    return origin == f"{scheme}://{host}" or (
        scheme == "http"
        and origin in {"http://127.0.0.1:5182", "http://localhost:5182"}
    )


def create_app(*, dist: Path | None = None, home: Path | None = None) -> FastAPI:
    paths = Home.resolve(home)
    dist = dist or web_assets()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        paths.initialize()
        password = app.state.auth.initialize()
        if password:
            print(f"首次初始化，管理密码（仅显示一次）：{password}", flush=True)
        initialize_prompts(app.state.settings.root)
        app.state.application = Application(paths)
        try:
            yield
        finally:
            await app.state.application.close()

    app = FastAPI(
        lifespan=lifespan,
        responses={code: {"model": Error} for code in (401, 403, 409, 422, 429)},
        title="Lunia",
        version=version("lunia"),
        openapi_url="/api/v1/openapi.json",
        docs_url=None,
        redoc_url=None,
    )
    app.state.auth = Auth(paths.root)
    app.state.settings = Settings(paths.root)
    app.include_router(observations.router, prefix="/api/v1")
    app.include_router(config.router, prefix="/api/v1")

    @app.middleware("http")
    async def protect(request: Request, call_next):
        if not request.url.path.startswith("/api/"):
            return await call_next(request)
        if request.url.hostname not in {"localhost", "127.0.0.1", "::1"} or (
            request.method not in {"GET", "HEAD"} and not trusted(request)
        ):
            return JSONResponse({"code": "forbidden", "message": "来源不受信任"}, 403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(AuthError)
    async def error(request: Request, exc: AuthError):
        return JSONResponse({"code": exc.code, "message": exc.message}, exc.status)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError):
        return JSONResponse({"code": "invalid_input", "message": "请求格式错误"}, 422)

    app.include_router(runtime.router, prefix="/api/v1")
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(system.router, prefix="/api/v1")

    for directory in ("assets", "fonts"):
        folder = dist / directory
        if folder.is_dir():
            app.mount(f"/{directory}", StaticFiles(directory=folder))

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
    def frontend(path: str) -> FileResponse:
        if path.partition("/")[0] in {"api", "assets", "fonts"}:
            raise HTTPException(404)
        index = dist / "index.html"
        if not index.is_file():
            raise HTTPException(503, "请在 frontend 目录执行 pnpm build 后重启服务")
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return app
