"""S4 交付数据落表（项目过程数据汇聚设计 §五 · P4 接入）。

数据源 = 本机 S4 交付端点 GET /api/platform/delivery/{batch_id}（§9.8 两层 JSON，修订②裁剪：
无 current_blocker/next_action，含 current_stage 与 message_ids 按 timeline_day 分组）。
一次同步一批：delivery_batches 记批次，五表按 batch_id 归组（同批重拉先清旧行）。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class DeliveryBatch(Base):
    """交付批次（一次同步一条；batch_id 唯一）。"""
    __tablename__ = "delivery_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    delivered_at: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    source_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False, default="")  # 增量门判据（2026-12-16 ②）
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=datetime.now)


class DeliveryProject(Base):
    """项目级交付卡（batch_id+project_no 唯一）。"""
    __tablename__ = "delivery_projects"
    __table_args__ = (UniqueConstraint("batch_id", "project_no", name="uq_delivery_project"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_no: Mapped[str] = mapped_column(String(64), nullable=False)
    project_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    platform_status: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    current_stage: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    latest_dynamic: Mapped[str] = mapped_column(Text, nullable=False, default="")
    email_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    message_ids: Mapped[str] = mapped_column(Text, nullable=False, default="[]")  # JSON 数组
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=datetime.now)


class DeliveryProjectTimeline(Base):
    """项目时间线（逐日一行；message_ids 按 timeline_day 分组，日级决策展开依据）。"""
    __tablename__ = "delivery_project_timelines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    project_no: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    timeline_day: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    timeline_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    key_owner: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    mail_subject: Mapped[str] = mapped_column(Text, nullable=False, default="")
    message_ids: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    decision: Mapped[str | None] = mapped_column(String(16), nullable=True)  # P5 决策落点
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=datetime.now)


class DeliveryTopic(Base):
    """专题级交付卡（batch_id+topic_code 唯一）。"""
    __tablename__ = "delivery_topics"
    __table_args__ = (UniqueConstraint("batch_id", "topic_code", name="uq_delivery_topic"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    topic_code: Mapped[str] = mapped_column(String(64), nullable=False)
    topic_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    latest_dynamic: Mapped[str] = mapped_column(Text, nullable=False, default="")
    email_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    confirm_status: Mapped[str] = mapped_column(String(32), nullable=False, default="final")
    message_ids: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=datetime.now)


class DeliveryTopicTimeline(Base):
    """专题时间线（逐日一行）。"""
    __tablename__ = "delivery_topic_timelines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    topic_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    timeline_day: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    timeline_summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    mail_subject: Mapped[str] = mapped_column(Text, nullable=False, default="")
    key_owner: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    confirm_status: Mapped[str] = mapped_column(String(32), nullable=False, default="final")
    message_ids: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    decision: Mapped[str | None] = mapped_column(String(16), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=datetime.now)


class DeliveryRemoval(Base):
    """退出事件账本（批 #72 §5.2 / 协议档 §十）：append-only，退出事实持久，不随查询重算。

    增量包 `removed` 字段落此；合并查询层按复活语义排除（delivery_current.removed_codes）——
    removed 且其后无任何新批次交付行才排除，项目翻案重开随新批重新交付即恢复可见；
    历史批次行零删除（批次账本语义保留）。entity 现行仅 'project'（专题行保留制，无专题 removed）。
    无独立种子写入者（round-4 设计同步取代旧 seed 方案）：首个水位纪元交付包（base_batch 空）
    的 removed[] 载入现行 done 集，经同一 removed 通道落账吸收（设计档 §5.1 / §1 被否备选第四条）。
    """
    __tablename__ = "delivery_removals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True, default="")
    entity: Mapped[str] = mapped_column(String(16), nullable=False, default="project")
    code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)   # project_no
    removed_at: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    created_at: Mapped[datetime | None] = mapped_column(DateTime, default=datetime.now)
