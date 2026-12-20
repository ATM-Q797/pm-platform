"""ORM 模型汇总。

导入所有模型类，使 SQLAlchemy 在 Base.metadata 中注册全部表。
创建/初始化数据库前必须先导入本模块。
"""
from app.models.resource import Resource
from app.models.user import User
from app.models.template import Template, TemplateDependency, TemplatePhase
from app.models.project import Project
from app.models.phase import Phase, ReworkLog, phase_assignee
from app.models.dependency import Dependency
from app.models.audit import ProjectDeleteRequest, OperationLog, PhaseChangeRequest, DataChangeEvent
from app.models.notification import Notification
from app.models.conflict_override import ConflictOverride
from app.models.status_snapshot import StatusSnapshot
from app.models.project_snapshot import ProjectSnapshot
from app.models.sync_config import SyncConfig
from app.models.sync_endpoint import SyncEndpoint
from app.models.topic_master import TopicMaster
from app.models.user_favorite import UserFavorite
from app.models.delivery import (
    DeliveryBatch,
    DeliveryProject,
    DeliveryProjectTimeline,
    DeliveryRemoval,
    DeliveryTopic,
    DeliveryTopicTimeline,
)
from app.models.aggregation_decision import AggregationDecision
from app.models.sync_job import SyncJob

__all__ = [
    "Resource",
    "User",
    "Template",
    "TemplatePhase",
    "TemplateDependency",
    "Project",
    "Phase",
    "ReworkLog",
    "phase_assignee",
    "Dependency",
    "ProjectDeleteRequest",
    "OperationLog",
    "PhaseChangeRequest",
    "DataChangeEvent",
    "Notification",
    "ConflictOverride",
    "UserFavorite",
    "StatusSnapshot",
    "ProjectSnapshot",
    "SyncConfig",
    "SyncEndpoint",
    "TopicMaster",
    "DeliveryBatch",
    "DeliveryProject",
    "DeliveryProjectTimeline",
    "DeliveryRemoval",
    "DeliveryTopic",
    "DeliveryTopicTimeline",
    "AggregationDecision",
    "SyncJob",
]
