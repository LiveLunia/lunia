from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(prefix="/system", tags=["System"])


class Health(BaseModel):
    status: Literal["ok"]


class Capabilities(BaseModel):
    auth: bool
    runtime_status: bool
    runtime_control: bool
    config_read: bool
    config_write: bool
    provider_test: bool
    prompts: bool
    secrets: bool
    studio: bool
    injection_edit: bool
    logs: bool
    turn_trace: bool
    plugins: bool
    workflow_execution: bool
    lab: bool
    benchmark: bool


@router.get("/health")
async def health() -> Health:
    """仅表示管理服务可响应。"""
    return Health(status="ok")


@router.get("/capabilities")
async def capabilities() -> Capabilities:
    """仅声明已实现的后端接口，与前端页面显隐无关。"""
    return Capabilities(
        auth=True,
        runtime_status=True,
        runtime_control=True,
        config_read=True,
        config_write=True,
        provider_test=True,
        prompts=True,
        secrets=True,
        studio=False,
        injection_edit=False,
        logs=True,
        turn_trace=True,
        plugins=False,
        workflow_execution=False,
        lab=False,
        benchmark=False,
    )
