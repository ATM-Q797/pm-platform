"""数据同步配置模型（平台对接 P1 配置登记批）。

单行配置表（id 恒为 1）：平台对接本地邮件提取系统（协议称「本机」）的登记面——
本机地址/端口、platform_id、预共享 system_key。
依据 docs/平台对接协议.md §一 登记 / §二 握手（H1 探活 GET /ping）。
system_key 是预共享凭据：存库不落代码库，接口回显脱敏（只回是否已设）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

# 协议版本常量（H2 握手携带 / H3 能力协商对照）：软件属性随代码升级走，不是现场配置项
PROTOCOL_VERSION = "1.0"

# 默认端口常量（协议 §九「默认端口 config 常量声明」）：后端单一来源（模型→schema）。
# 前端镜像 DEFAULT_SYNC_PORT（api/syncConfig.ts）——跨语言无共享来源，改默认端口需两侧同步（评审终轮#2）。
# 值 = 8765（本机 config.WEB_PORT 实值，round1#2 裁定：默认值对齐实际部署，杜绝「表单预填 8080 保存即握手超时」的陷阱）
DEFAULT_PORT = 8765


class SyncConfig(Base):
    """同步配置（单行，id=1）。首次保存时创建，之后原行更新。"""
    __tablename__ = "sync_config"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    # 本地邮件提取系统的地址与端口（协议「本机」；平台从这里发 /ping 与同步包）
    system_host: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    system_port: Mapped[int] = mapped_column(Integer, nullable=False, default=DEFAULT_PORT)
    platform_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    system_key: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.current_timestamp(), onupdate=func.current_timestamp()
    )
