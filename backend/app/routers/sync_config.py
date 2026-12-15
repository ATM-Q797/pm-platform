"""数据同步配置 API（平台对接 P1 配置登记批）。

- GET  /api/sync-config       读配置（system_key 脱敏回显）
- PUT  /api/sync-config       写配置（单行 upsert；system_key 留空 = 不改）
- POST /api/sync-config/test  连接测试 = 协议 H1 探活（GET http://<本机>:<端口>/ping）

权限：仅 admin（配置含预共享凭据，与审核管理中心入口一致；reporter 由
main.py 封锁矩阵默认拒）。依据 docs/平台对接协议.md §一 登记 / §二 H1。
"""
from __future__ import annotations

import time

import httpx
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.deps import require_role
from app.database import get_db
from app.models import User
from app.models.sync_config import PROTOCOL_VERSION, SyncConfig
from app.schemas.sync_config import (
    HandshakeResult,
    SyncConfigOut,
    SyncConfigUpdate,
    TestConnectionResult,
    validate_system_host,
)

router = APIRouter(prefix="/api/sync-config", tags=["数据同步配置"])

_PING_TIMEOUT_SECONDS = 5.0


def _get_row(db: Session) -> SyncConfig | None:
    """单行配置：id 恒为 1，不存在时返回 None（不静默建行——首次保存才建）。"""
    return db.get(SyncConfig, 1)


def _display_host(raw: str) -> str:
    """回显用主机名（#44）：与 test_connection 同一把尺（validate_system_host 规范化）；
    存量坏值不让 GET 掀翻，退化为 strip 原样。"""
    try:
        return validate_system_host(raw or "")
    except ValueError:
        return (raw or "").strip()


def _to_out(row: SyncConfig | None) -> SyncConfigOut:
    if row is None:
        return SyncConfigOut(protocol_version=PROTOCOL_VERSION)
    return SyncConfigOut(
        configured=bool(row.system_host and row.platform_id and row.system_key),
        system_host=_display_host(row.system_host),
        system_port=row.system_port,
        platform_id=row.platform_id,
        has_system_key=bool(row.system_key),
        protocol_version=PROTOCOL_VERSION,
        updated_at=row.updated_at,
    )


def _apply_update(row: SyncConfig, payload: SyncConfigUpdate) -> None:
    row.system_host = payload.system_host.strip()
    row.system_port = payload.system_port
    row.platform_id = payload.platform_id.strip()
    if payload.system_key.strip():  # 留空 = 不改（明确契约，不静默清空凭据）
        row.system_key = payload.system_key.strip()


@router.get("", response_model=SyncConfigOut)
def get_sync_config(
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """读同步配置（单行）。system_key 脱敏：只回是否已设置，永不回明文。"""
    return _to_out(_get_row(db))


@router.put("", response_model=SyncConfigOut)
def update_sync_config(
    payload: SyncConfigUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """写同步配置（单行 upsert）。system_key 留空 = 保留现值不改。"""
    row = _get_row(db)
    if row is None:
        row = SyncConfig(id=1)
        db.add(row)
    _apply_update(row, payload)
    try:
        db.commit()
    except IntegrityError:
        # 并发首存竞态（#43）：两请求同时见 row=None 各自 add(id=1) → 后到者撞主键。
        # 回滚后重读走更新路径（另一请求已建行）——同款 200，不裸 500。
        db.rollback()
        row = _get_row(db)
        if row is None:
            raise
        _apply_update(row, payload)
        db.commit()
    db.refresh(row)
    return _to_out(row)


@router.post("/test", response_model=TestConnectionResult)
def test_connection(
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """连接测试 = 协议 H1 探活：GET http://<本机>:<端口>/ping。

    连接失败是合法阴性结果（ok=false + 可读原因）；
    未配置地址时 400——测试需要目标，缺目标是请求错误不是阴性结果。
    """
    row = _get_row(db)
    if row is None or not row.system_host:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "尚未配置本机地址，无法测试连接")
    # 存量行防御（评审补修二轮#1）：入口校验只挡新写入，拼 URL 前对旧行复用同一把尺，
    # 防补修前写入的畸形 host 直拼出吞端口 URL 误导排障
    try:
        # 用规范化返回值拼 URL（评审终轮#1）：包边空白的存量 host 不能拼出带空格的畸形 URL
        host = validate_system_host(row.system_host)
    except ValueError as exc:
        return TestConnectionResult(ok=False, error=f"已存配置的本机地址不合法：{exc}")
    url = f"http://{host}:{row.system_port}/ping"
    started = time.perf_counter()
    try:
        resp = httpx.get(url, timeout=_PING_TIMEOUT_SECONDS)
    except httpx.TimeoutException:
        return TestConnectionResult(ok=False, error=f"连接超时（{url}，{_PING_TIMEOUT_SECONDS:g}s 无响应）")
    except httpx.HTTPError as exc:
        return TestConnectionResult(ok=False, error=f"无法连接 {url}：{exc.__class__.__name__}")
    except Exception as exc:  # noqa: BLE001 —— 契约闭合：任何异常回可读原因，不抛裸 500
        return TestConnectionResult(ok=False, error=f"连接测试异常：{exc.__class__.__name__}: {exc}")
    latency_ms = int((time.perf_counter() - started) * 1000)
    if resp.status_code != 200:
        return TestConnectionResult(ok=False, error=f"{url} 返回 HTTP {resp.status_code}")
    try:
        body = resp.json()
    except ValueError:
        return TestConnectionResult(ok=False, error=f"{url} 返回非 JSON 内容")
    # 协议 H1 响应值为 "alive"（docs/平台对接协议.md §二）；"ok" 为联调期兼容值，以协议值为准
    if not isinstance(body, dict) or body.get("status") not in ("alive", "ok"):
        return TestConnectionResult(ok=False, error=f"/ping 响应异常：{body}")
    pv = body.get("protocol_version")
    return TestConnectionResult(
        ok=True,
        # 类型畸形降级为未知（评审补修#2）：alive=连通语义不变，不让 pydantic 校验裸抛 500
        protocol_version=pv if isinstance(pv, str) else None,
        latency_ms=latency_ms,
    )


@router.post("/test/handshake", response_model=HandshakeResult)
def test_handshake(
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """握手测试 = 协议 H1→H2 两段链：探活（/ping）→ 身份对齐（/handshake）。

    两段各自呈现（ping_ok / handshake_ok）——诊断时一眼定位卡在哪段；
    H2 成功回显 pool_version 与增量水位（九步时序的握手段实物）。
    """
    row = _get_row(db)
    if row is None or not row.system_host:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "尚未配置本机地址，无法测试握手")
    if not row.platform_id or not row.system_key:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "尚未配置 platform_id 或 system_key——握手需要双方向亮身份")
    try:
        # 规范化返回值拼 URL（P1 终轮#1 同尺）：包边空白不能拼出畸形 URL
        host = validate_system_host(row.system_host)
    except ValueError as exc:
        return HandshakeResult(ok=False, ping_ok=False, error=f"已存配置的本机地址不合法：{exc}", error_stage="config")
    base = f"http://{host}:{row.system_port}"

    # ── H1 探活 ──
    try:
        resp = httpx.get(f"{base}/ping", timeout=_PING_TIMEOUT_SECONDS)
    except httpx.TimeoutException:
        return HandshakeResult(ok=False, ping_ok=False, error=f"H1 探活超时（{base}/ping，{_PING_TIMEOUT_SECONDS:g}s 无响应）", error_stage="ping")
    except httpx.HTTPError as exc:
        return HandshakeResult(ok=False, ping_ok=False, error=f"无法连接 {base}：{exc.__class__.__name__}", error_stage="ping")
    except Exception as exc:  # noqa: BLE001 —— 契约闭合：任何异常回可读原因
        return HandshakeResult(ok=False, ping_ok=False, error=f"H1 探活异常：{exc.__class__.__name__}: {exc}", error_stage="ping")
    if resp.status_code != 200:
        return HandshakeResult(ok=False, ping_ok=False, error=f"{base}/ping 返回 HTTP {resp.status_code}", error_stage="ping")
    try:
        ping_body = resp.json()
    except ValueError:
        return HandshakeResult(ok=False, ping_ok=False, error=f"{base}/ping 返回非 JSON 内容", error_stage="ping")
    if not isinstance(ping_body, dict) or ping_body.get("status") not in ("alive", "ok"):
        return HandshakeResult(ok=False, ping_ok=False, error=f"/ping 响应异常：{ping_body}（协议值 status=alive）", error_stage="ping")

    # ── H2 身份对齐 ──
    payload = {
        "platform_id": row.platform_id,
        "system_key": row.system_key,
        "protocol_version": PROTOCOL_VERSION,
        "ts": int(time.time()),  # UTC 秒（协议 §九：本机 ±5min 漂移容忍）
    }
    try:
        resp2 = httpx.post(f"{base}/handshake", json=payload, timeout=_PING_TIMEOUT_SECONDS * 2)
    except httpx.TimeoutException:
        return HandshakeResult(ok=False, ping_ok=True, handshake_ok=False, error=f"H2 握手超时（{base}/handshake）", error_stage="handshake")
    except httpx.HTTPError as exc:
        return HandshakeResult(ok=False, ping_ok=True, handshake_ok=False, error=f"H2 请求失败：{exc.__class__.__name__}", error_stage="handshake")
    except Exception as exc:  # noqa: BLE001
        return HandshakeResult(ok=False, ping_ok=True, handshake_ok=False, error=f"H2 异常：{exc.__class__.__name__}: {exc}", error_stage="handshake")
    try:
        hb = resp2.json()
    except ValueError:
        return HandshakeResult(ok=False, ping_ok=True, handshake_ok=False, error=f"{base}/handshake 返回非 JSON 内容", error_stage="handshake")
    if resp2.status_code != 200 or not isinstance(hb, dict) or hb.get("status") != "ok":
        code = hb.get("code") if isinstance(hb, dict) else None
        reason = hb.get("reason") if isinstance(hb, dict) else str(hb)[:200]
        return HandshakeResult(
            ok=False, ping_ok=True, handshake_ok=False,
            error=f"H2 身份对齐失败（HTTP {resp2.status_code}{f' · {code}' if code else ''}）：{reason}",
            error_stage="handshake",
        )
    return HandshakeResult(
        ok=True,
        ping_ok=True,
        handshake_ok=True,
        pool_version=hb.get("pool_version") if isinstance(hb.get("pool_version"), str) else None,
        watermarks=hb.get("watermarks") if isinstance(hb.get("watermarks"), list) else [],
        warning=hb.get("warning") if isinstance(hb.get("warning"), str) else None,
    )
