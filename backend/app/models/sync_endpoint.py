"""多实例对接端点模型（P1.5：类大模型 API KEY 的标识与密钥管理）。

场景：后续开放其他管理员接入各自邮箱数据 = N 组独立「平台↔本机」1:1 连接（协议零改动，
各组独立握手）。每行 = 一个对接实例：自定义标识 platform_id + 平台生成密钥 + 本机地址。
key 存库明文（出示方必须可读才能在握手/发包时出示——与 LLM 平台验证方哈希存储的本质差异，
用户 2026-12-14 批准口径①）；回显脱敏：≥8 位只回尾 4 位，短 key 只回「…」，明文仅生成/轮换时返回一次。
迁移：旧单行 sync_config 首次访问时迁入本表首行（见 services/sync_endpoint_migration.ensure_migrated）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base
from app.models.sync_config import DEFAULT_PORT


class SyncEndpoint(Base):
    """对接端点（多行）。platform_id 全表唯一（一个标识一个 key，用户口径①）。"""
    __tablename__ = "sync_endpoint"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    platform_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    system_key: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    system_host: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    system_port: Mapped[int] = mapped_column(Integer, nullable=False, default=DEFAULT_PORT)
    remark: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    # 时间基准统一本地（round-1 #4）：全 Python 侧 default，不混 SQLite CURRENT_TIMESTAMP（UTC）
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=datetime.now)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=datetime.now, onupdate=datetime.now)
    last_handshake_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_handshake_ok: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
