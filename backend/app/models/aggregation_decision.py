"""日级决策账本（项目过程数据汇聚设计 §五 aggregation_decisions · P5）。

键 = (target_type, target_code, timeline_day)，跨同步持久；决策回推.csv 的源。
push_status: pending（待下发）| pushed（随某批已下发，pushed_batch_id 记该批）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class AggregationDecision(Base):
    __tablename__ = "aggregation_decisions"
    __table_args__ = (UniqueConstraint("target_type", "target_code", "timeline_day",
                                        name="uq_aggregation_decision"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    target_type: Mapped[str] = mapped_column(String(16), nullable=False)   # project | topic
    target_code: Mapped[str] = mapped_column(String(64), nullable=False)
    timeline_day: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    decision: Mapped[str] = mapped_column(String(16), nullable=False)      # confirm | reject
    message_ids: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    push_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")  # pending | pushed
    pushed_batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    decided_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, default=datetime.now)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=datetime.now)
