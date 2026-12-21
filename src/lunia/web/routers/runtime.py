from fastapi import APIRouter, Depends, Request

from lunia.application import Application, Conflict, RuntimeStatus

from ..auth import AuthError
from .auth import require_admin

router = APIRouter(
    prefix="/runtime", tags=["Runtime"], dependencies=[Depends(require_admin)]
)


@router.get("/status")
async def status(request: Request) -> RuntimeStatus:
    return request.app.state.application.snapshot()


@router.post("/start")
@router.post("/stop")
@router.post("/abort")
@router.post("/restart")
async def control(request: Request) -> RuntimeStatus:
    app: Application = request.app.state.application
    command = request.url.path.rsplit("/", 1)[-1]
    try:
        if command == "start":
            app.start()
        else:
            app.stop(force=command == "abort", restart=command == "restart")
    except Conflict as exc:
        raise AuthError(409, "runtime_conflict", "当前角色状态不允许此操作") from exc
    return app.snapshot()
