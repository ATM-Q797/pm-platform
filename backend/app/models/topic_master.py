"""专题主数据模型（项目过程数据汇聚设计 §五 · P3）。

topic_master 7 列契约同构（协议 §三 专题清单.csv）：topic_code / 显示名 / 判据描述 /
主题词 / 排除词 / 发件人 / 是否启用；多值字段平台侧存「｜」分隔原文，导出直落 CSV（本机
anchor_pool.topic_pool 按「｜」拆分消费）。topic_code 唯一（协议 E2002：一个码一个语义）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class TopicMaster(Base):
    """平台专题主数据（权威源——协议 §一：专题主数据在平台侧，随同步包下发本机）。"""
    __tablename__ = "topic_master"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    topic_code: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    criteria_desc: Mapped[str] = mapped_column(Text, nullable=False, default="")
    keywords: Mapped[str] = mapped_column(Text, nullable=False, default="")      # 「｜」分隔
    exclude_words: Mapped[str] = mapped_column(Text, nullable=False, default="")  # 「｜」分隔
    senders: Mapped[str] = mapped_column(Text, nullable=False, default="")        # 「｜」分隔
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[int | None] = mapped_column(ForeignKey("user_account.id"))
    created_at: Mapped[datetime | None] = mapped_column(DateTime, server_default=func.current_timestamp())
    updated_at: Mapped[datetime | None] = mapped_column(
        DateTime, server_default=func.current_timestamp(), onupdate=func.current_timestamp()
    )
