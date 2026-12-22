import asyncio

from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect

from lunia.observations import Observations, RequestDetail, RequestSummary

from ..auth import AuthError
from .auth import require_admin, token

router = APIRouter(tags=["Observations"])


@router.get("/turns", dependencies=[Depends(require_admin)])
async def turns(request: Request) -> list[RequestSummary]:
    history: Observations = request.app.state.application.history
    return list(reversed(history.requests))


@router.get("/turns/{turn_id}", dependencies=[Depends(require_admin)])
async def detail(
    turn_id: str, request: Request, runtime_id: str | None = None
) -> list[RequestDetail]:
    history: Observations = request.app.state.application.history
    items = [
        item
        for item in history.requests
        if item.turn_id == turn_id
        and (runtime_id is None or item.runtime_id == runtime_id)
    ]
    if not items:
        raise AuthError(404, "unknown_turn", "轮次不存在或已过期")
    return items


@router.websocket("/ws/logs")
async def logs(
    ws: WebSocket, after: int | None = None, stream_id: str | None = None
) -> None:
    from ..app import trusted

    auth = ws.app.state.auth
    if not trusted(ws) or not await asyncio.to_thread(auth.valid, token(ws)):
        await ws.close(code=1008)
        return
    await ws.accept()
    history = None
    cursor = 0
    try:
        while True:
            current: Observations = ws.app.state.application.history
            if current is not history or (
                current.logs and current.logs[0].id > cursor + 1
            ):
                start = after if history is None else cursor
                gap = (stream_id is not None and stream_id != current.stream_id) or (
                    start is not None
                    and (
                        start < 0
                        or start > current.sequence
                        or bool(current.logs and current.logs[0].id > start + 1)
                    )
                )
                stream_id = current.stream_id
                history = current
                cursor = current.sequence
                await ws.send_json(
                    {
                        "type": "history",
                        "stream_id": stream_id,
                        "cursor": cursor,
                        "gap": gap,
                        "items": [
                            e.model_dump(mode="json")
                            for e in current.logs
                            if gap or start is None or e.id > start
                        ],
                    }
                )
            else:
                for item in list(current.logs):
                    if item.id > cursor:
                        await ws.send_json(
                            {"type": "log", "data": item.model_dump(mode="json")}
                        )
                        cursor = item.id
            try:
                message = await asyncio.wait_for(ws.receive(), 0.5)
                if message["type"] == "websocket.disconnect":
                    return
                await ws.close(code=1008)
                return
            except TimeoutError:
                if not await asyncio.to_thread(auth.valid, token(ws)):
                    await ws.close(code=1008)
                    return
    except WebSocketDisconnect:
        return
