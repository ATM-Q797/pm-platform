"""平台同步作业账本（批 #87 T3 · 设计档《同步链异步作业化》§3.1 · 台账 #87）。

状态机 sending → accepted → pulling → done ∥ failed（failed 为唯一异常终态）。
持久账本先例 = delivery_* 五表（R5：内存记账重启即丢，违背 US3-4 刷新恢复）；
建表走 Base.metadata.create_all 既有幂等机制（app/main.py 启动钩子），无独立迁移脚本。
终态行留存 7 天、新同步时机会性清理（决策 6：无调度器，sync_send 受理段入口顺带删）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SyncJob(Base):
    """一次「数据同步」的作业行（batch_id 唯一——发包时生成的微秒批次号）。"""

    __tablename__ = "sync_jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    endpoint_id: Mapped[int | None] = mapped_column(Integer, nullable=True)   # 端点删除后呈现面不悬空（platform_id 冗余承载）
    platform_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="sending")
    first_receipt: Mapped[str | None] = mapped_column(Text, nullable=True)    # 本机一段回执原文（JSON）
    compute_reads: Mapped[str | None] = mapped_column(Text, nullable=True)    # done 态本机运算读数（reads + source_fingerprint，JSON）
    delivery: Mapped[str | None] = mapped_column(Text, nullable=True)         # finalize 落表摘要（现行 SyncSendResult.delivery 同构，JSON）
    error: Mapped[str | None] = mapped_column(Text, nullable=True)            # failed 可读原因 / pulling 态 delivery_error（可重拉面）
    miss_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # not_found 连续计数（三振判据）
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=datetime.now)  # 总时限判据（1800s）
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=datetime.now, onupdate=datetime.now)
    finalized_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)  # 终态时刻
