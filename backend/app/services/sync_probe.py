"""握手探测服务（P1.5 多端点共用）：H1→H2 两段链实测。

从 routers/sync_config.test_handshake 抽出的同尺实现（该路由保留原实现不动——
其测试以 sync_config.httpx 为 mock 面，重构会打破既有 30 用例；此处独立一份，
注释互指防漂移）。返回 dict 与 HandshakeResult 同形状。
"""
from __future__ import annotations

import time

import httpx

from app.models.sync_config import PROTOCOL_VERSION
from app.schemas.sync_config import validate_system_host

_PING_TIMEOUT_SECONDS = 5.0


def run_handshake_test(system_host: str, system_port: int, platform_id: str, system_key: str) -> dict:
    """对给定端点走 H1 /ping → H2 /handshake；任何失败回可读原因 + 失败段（error_stage）。"""
    try:
        host = validate_system_host(system_host)
    except ValueError as exc:
        return {"ok": False, "ping_ok": False, "error": f"端点地址不合法：{exc}", "error_stage": "config"}
    if not platform_id or not system_key:
        return {"ok": False, "ping_ok": False, "error": "该端点缺 platform_id 或 system_key", "error_stage": "config"}
    base = f"http://{host}:{system_port}"

    # ── H1 探活 ──
    try:
        resp = httpx.get(f"{base}/ping", timeout=_PING_TIMEOUT_SECONDS)
    except httpx.TimeoutException:
        return {"ok": False, "ping_ok": False, "error": f"H1 探活超时（{base}/ping）", "error_stage": "ping"}
    except httpx.HTTPError as exc:
        return {"ok": False, "ping_ok": False, "error": f"无法连接 {base}：{exc.__class__.__name__}", "error_stage": "ping"}
    except Exception as exc:  # noqa: BLE001 —— 契约闭合
        return {"ok": False, "ping_ok": False, "error": f"H1 探活异常：{exc.__class__.__name__}: {exc}", "error_stage": "ping"}
    if resp.status_code != 200:
        return {"ok": False, "ping_ok": False, "error": f"{base}/ping 返回 HTTP {resp.status_code}", "error_stage": "ping"}
    try:
        pb = resp.json()
    except ValueError:
        return {"ok": False, "ping_ok": False, "error": f"{base}/ping 返回非 JSON 内容", "error_stage": "ping"}
    if not isinstance(pb, dict) or pb.get("status") not in ("alive", "ok"):
        return {"ok": False, "ping_ok": False, "error": f"/ping 响应异常：{pb}", "error_stage": "ping"}

    # ── H2 身份对齐 ──
    payload = {"platform_id": platform_id, "system_key": system_key,
               "protocol_version": PROTOCOL_VERSION, "ts": int(time.time())}
    try:
        resp2 = httpx.post(f"{base}/handshake", json=payload, timeout=_PING_TIMEOUT_SECONDS * 2)
    except httpx.TimeoutException:
        return {"ok": False, "ping_ok": True, "handshake_ok": False, "error": f"H2 握手超时（{base}/handshake）", "error_stage": "handshake"}
    except httpx.HTTPError as exc:
        return {"ok": False, "ping_ok": True, "handshake_ok": False, "error": f"H2 请求失败：{exc.__class__.__name__}", "error_stage": "handshake"}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "ping_ok": True, "handshake_ok": False, "error": f"H2 异常：{exc.__class__.__name__}: {exc}", "error_stage": "handshake"}
    try:
        hb = resp2.json()
    except ValueError:
        return {"ok": False, "ping_ok": True, "handshake_ok": False, "error": f"{base}/handshake 返回非 JSON 内容", "error_stage": "handshake"}
    if resp2.status_code != 200 or not isinstance(hb, dict) or hb.get("status") != "ok":
        code = hb.get("code") if isinstance(hb, dict) else None
        reason = hb.get("reason") if isinstance(hb, dict) else str(hb)[:200]
        return {"ok": False, "ping_ok": True, "handshake_ok": False,
                "error": f"H2 身份对齐失败（HTTP {resp2.status_code}{f' · {code}' if code else ''}）：{reason}",
                "error_stage": "handshake"}
    return {"ok": True, "ping_ok": True, "handshake_ok": True,
            "pool_version": hb.get("pool_version") if isinstance(hb.get("pool_version"), str) else None,
            "watermarks": hb.get("watermarks") if isinstance(hb.get("watermarks"), list) else [],
            "warning": hb.get("warning") if isinstance(hb.get("warning"), str) else None}
