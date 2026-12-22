import asyncio
import ipaddress
import socket

import httpx
from fastapi import APIRouter, Depends, Request

from ..auth import AuthError
from ..config import (
    Probe,
    PromptChange,
    Prompts,
    RestorePrompt,
    SecretChange,
    Settings,
    Snapshot,
    Update,
    editing,
    resolve,
)
from .auth import require_admin

router = APIRouter(tags=["Config"], dependencies=[Depends(require_admin)])


@router.get("/config")
def get_config(request: Request) -> Snapshot:
    with editing():
        return request.app.state.settings.snapshot(
            request.app.state.application.task is not None
            and request.app.state.application.revision
            != request.app.state.settings.revision()
        )


@router.post("/config/validate", status_code=204)
def validate(body: Update, request: Request) -> None:
    with editing():
        request.app.state.settings.update(body, True)


@router.put("/config")
def save(body: Update, request: Request) -> Snapshot:
    with editing():
        settings: Settings = request.app.state.settings
        settings.update(body)
        return settings.snapshot(request.app.state.application.task is not None)


@router.put("/config/secret")
def secret(body: SecretChange, request: Request) -> Snapshot:
    with editing():
        settings: Settings = request.app.state.settings
        settings.secret(body)
        return settings.snapshot(request.app.state.application.task is not None)


@router.get("/prompts")
def prompts(request: Request) -> Prompts:
    with editing():
        return request.app.state.settings.prompts(
            request.app.state.application.task is not None
            and request.app.state.application.revision
            != request.app.state.settings.revision()
        )


@router.put("/prompts")
def write_prompt(body: PromptChange, request: Request) -> Prompts:
    with editing():
        settings: Settings = request.app.state.settings
        settings.write_prompt(body)
        return settings.prompts(request.app.state.application.task is not None)


@router.post("/prompts/restore")
def restore_prompt(body: RestorePrompt, request: Request) -> Prompts:
    with editing():
        settings: Settings = request.app.state.settings
        settings.restore_prompt(body)
        return settings.prompts(request.app.state.application.task is not None)


def probe_target(settings: Settings, body: Probe) -> tuple[httpx.URL, str]:
    with editing():
        settings.check(body.revision)
        doc = settings.load()
        item = doc["llm"]["providers"][body.provider]
        if not item.get("enabled", True):
            raise AuthError(409, "disabled", "服务商已禁用")
        key, _ = resolve(settings.root, doc, body.provider)
        if not key:
            raise AuthError(409, "missing_key", "请配置密钥")
        settings.check(body.revision)
        return httpx.URL(item["base_url"].rstrip("/") + "/models"), key


@router.post("/config/test", status_code=204)
async def probe(body: Probe, request: Request) -> None:
    url, key = await asyncio.to_thread(probe_target, request.app.state.settings, body)
    try:
        async with asyncio.timeout(8):
            # 固定已检查的 IP，Host、证书验证与 SNI 保留原主机。
            host = url.raw_host.decode()
            addresses = await asyncio.get_running_loop().getaddrinfo(
                host,
                url.port or (443 if url.scheme == "https" else 80),
                type=socket.SOCK_STREAM,
            )
            ip = ipaddress.ip_address(addresses[0][4][0])
            local = host in ("localhost", "127.0.0.1", "::1") and ip.is_loopback
            if not local and (
                not ip.is_global or ip.is_multicast or url.scheme != "https"
            ):
                raise AuthError(
                    422, "invalid_target", "仅支持公网 HTTPS 或本机回环模型"
                )
            async with httpx.AsyncClient(
                trust_env=False, follow_redirects=False, timeout=5
            ) as client:
                async with client.stream(
                    "GET",
                    url.copy_with(host=str(ip)),
                    headers={
                        "Host": url.netloc.decode(),
                        "Authorization": "Bearer " + key,
                    },
                    extensions={"sni_hostname": host},
                ) as response:
                    response.raise_for_status()
    except httpx.HTTPError, OSError, ValueError:
        raise AuthError(502, "provider_failed", "服务商连接或认证失败") from None
