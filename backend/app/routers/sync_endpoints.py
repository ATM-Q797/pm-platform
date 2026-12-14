"""多实例对接端点 API（P1.5：类大模型 API KEY 的标识与密钥管理）。

- GET    /api/sync-endpoints            列表（key 脱敏只回尾 4 位）
- POST   /api/sync-endpoints            新建标识（key 留空 = 平台生成；明文仅本响应一次性回显）
- PUT    /api/sync-endpoints/{id}       改地址/备注/启用（key 留空 = 不改）
- POST   /api/sync-endpoints/{id}/rotate-key  轮换密钥（明文一次性回显，旧 key 立即失效）
- DELETE /api/sync-endpoints/{id}       删除端点
- POST   /api/sync-endpoints/{id}/test-handshake  按行 H1→H2 握手测试（services/sync_probe）

权限：全部 admin（用户 2026-12-11 裁定）。key 存库明文（出示方必须可读——用户口径①，
与 LLM 平台验证方哈希存储的本质差异）；回显一律脱敏，明文仅生成/轮换响应出现一次。
迁移：旧单行 sync_config 首次访问迁入本表首行（_ensure_migrated，幂等）。
"""
from __future__ import annotations

import logging
import secrets

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.deps import require_role
from app.database import get_db
from app.models import SyncConfig, SyncEndpoint, User
from app.schemas.sync_config import clean_system_key
from app.schemas.sync_endpoint import (
    SyncEndpointCreate,
    SyncEndpointKeyOut,
    SyncEndpointOut,
    SyncEndpointUpdate,
)
from app.services.sync_probe import run_handshake_test

router = APIRouter(prefix="/api/sync-endpoints", tags=["对接端点管理"])


logger = logging.getLogger(__name__)


def _gen_key() -> str:
    """平台生成密钥（用户口径①「Key 由平台生成后对应标识」）——类大模型 API KEY 形制。"""
    return "sk-" + secrets.token_urlsafe(24)


def _to_out(row: SyncEndpoint) -> SyncEndpointOut:
    return SyncEndpointOut(
        id=row.id, platform_id=row.platform_id,
        system_host=row.system_host, system_port=row.system_port,
        remark=row.remark, enabled=row.enabled,
        has_system_key=bool(row.system_key),
        key_tail=("…" + row.system_key[-4:]) if row.system_key else "",
        created_at=row.created_at, updated_at=row.updated_at,
        last_handshake_at=row.last_handshake_at, last_handshake_ok=row.last_handshake_ok,
    )


def _ensure_migrated(db: Session) -> str | None:
    """旧单行 sync_config → 本表首行（幂等：表空才迁；P1 配置无感过渡）。

    返回迁移受阻原因（None = 无事或已迁）——调用方上浮到用户面（round-3 #2）：
    挡迁移是对的（坏 key 进 multipart 破坏分片结构），但病根必须可见，
    不许让用户往「没建过标识」的错误方向排障。
    """
    if db.scalar(select(func.count()).select_from(SyncEndpoint)):
        return None
    old = db.get(SyncConfig, 1)
    if old is not None and old.platform_id:
        try:
            safe_key = clean_system_key(old.system_key)  # 迁移拷贝同过值域闸（round-2 #1）：挡旧写入面旁路
        except ValueError as exc:
            logger.warning("旧配置迁移受阻：%s", exc)
            return "旧配置迁移受阻：%s——请到「对接配置」新建标识替代旧配置" % exc
        db.add(SyncEndpoint(
            platform_id=old.platform_id, system_key=safe_key,
            system_host=old.system_host, system_port=old.system_port,
            remark="自单行配置迁移", enabled=True,
        ))
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
    return None


@router.get("", response_model=list[SyncEndpointOut])
def list_endpoints(
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    _ensure_migrated(db)
    return [_to_out(r) for r in db.scalars(select(SyncEndpoint).order_by(SyncEndpoint.id))]


@router.post("", response_model=SyncEndpointKeyOut, status_code=201)
def create_endpoint(
    payload: SyncEndpointCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """新建标识。密钥明文**仅此响应一次**（前端弹窗展示+复制，关闭后不再显示）。"""
    _ensure_migrated(db)
    code = payload.platform_id.strip()
    dup = db.scalar(select(SyncEndpoint).where(SyncEndpoint.platform_id == code))
    if dup is not None:
        raise HTTPException(status_code=409, detail=f"platform_id 重复：{code}（一个标识一个 key，请换标识）")
    key = payload.system_key.strip() or _gen_key()
    row = SyncEndpoint(
        platform_id=code, system_key=key,
        system_host=payload.system_host.strip(), system_port=payload.system_port,
        remark=payload.remark.strip(), enabled=True,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"platform_id 重复：{code}") from exc
    db.refresh(row)
    return SyncEndpointKeyOut(id=row.id, platform_id=row.platform_id, system_key=key, rotated=False)


@router.put("/{endpoint_id}", response_model=SyncEndpointOut)
def update_endpoint(
    endpoint_id: int,
    payload: SyncEndpointUpdate,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """改地址/备注/启用；key 留空 = 不改（轮换走专用端点，语义不混）。"""
    row = db.get(SyncEndpoint, endpoint_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"端点不存在：{endpoint_id}")
    row.system_host = payload.system_host.strip()
    row.system_port = payload.system_port
    row.remark = payload.remark.strip()
    row.enabled = payload.enabled
    if payload.system_key.strip():
        row.system_key = payload.system_key.strip()
    db.commit()
    db.refresh(row)
    return _to_out(row)


@router.post("/{endpoint_id}/rotate-key", response_model=SyncEndpointKeyOut)
def rotate_key(
    endpoint_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """轮换密钥：新值一次性回显，旧值立即失效（本机登记侧须同步改——手册 §八）。"""
    row = db.get(SyncEndpoint, endpoint_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"端点不存在：{endpoint_id}")
    key = _gen_key()
    row.system_key = key
    db.commit()
    db.refresh(row)
    return SyncEndpointKeyOut(id=row.id, platform_id=row.platform_id, system_key=key, rotated=True)


@router.delete("/{endpoint_id}")
def delete_endpoint(
    endpoint_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    row = db.get(SyncEndpoint, endpoint_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"端点不存在：{endpoint_id}")
    db.delete(row)
    db.commit()
    return {"ok": True, "deleted": endpoint_id}


@router.post("/{endpoint_id}/test-handshake")
def test_handshake(
    endpoint_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """按行握手测试（services/sync_probe 同尺）；结果留痕 last_handshake_at/ok。"""
    row = db.get(SyncEndpoint, endpoint_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"端点不存在：{endpoint_id}")
    result = run_handshake_test(row.system_host, row.system_port, row.platform_id, row.system_key)
    from datetime import datetime
    row.last_handshake_at = datetime.now()
    row.last_handshake_ok = bool(result.get("ok"))
    db.commit()
    return result
