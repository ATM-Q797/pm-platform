"""Project 的 Pydantic 模型，以及甘特图/资源负载专用响应。"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

from app.schemas.dependency import DependencyRead
from app.schemas.phase import PhaseRead
from app.schemas.template import TemplateBrief

# 项目状态合法值（PROJECT_SHELVE §2.1；2026-08-28 用户决策：旧值「已搁置」兼容已移除——
# 库中旧值已迁移，非法值一律 422）
PROJECT_STATUSES = ("未开始", "进行中", "已完成", "搁置")


class ProjectBase(BaseModel):
    code: str
    category: str  # 招标/量产/定制/改造
    name: str
    owner: str
    market: str  # 国内/海外
    status: str = "未开始"  # 未开始/进行中/已完成/搁置
    priority: str | None = None  # 高/中/低
    plan_start: date | None = None
    plan_end: date | None = None
    template_id: int | None = None
    remark: str | None = None
    is_special: bool = False  # 专项项目标记（SPECIAL_PROJECT §一）
    managed_by: int | None = None  # 项目负责人 user_id


class ProjectCreate(ProjectBase):
    # 项目编号系统自动生成（连续整数），创建时可不传
    code: str | None = None


class ProjectUpdate(BaseModel):
    code: str | None = None
    category: str | None = None
    name: str | None = None
    owner: str | None = None
    market: str | None = None
    status: str | None = None
    priority: str | None = None
    plan_start: date | None = None
    plan_end: date | None = None
    template_id: int | None = None
    remark: str | None = None
    is_special: bool | None = None  # 专项项目标记（SPECIAL_PROJECT §一）
    managed_by: int | None = None  # 项目负责人 user_id

    @field_validator("status")
    @classmethod
    def _normalize_status(cls, v: str | None) -> str | None:
        """状态校验（PROJECT_SHELVE 决策 1；2026-08-28 起旧值兼容已移除）。

        - 仅接受 未开始/进行中/已完成/搁置
        - 非法值（含旧值「已搁置」）→ 422
        - None / 未传 → 不校验（部分更新语义）
        """
        if v is None:
            return v
        if v not in PROJECT_STATUSES:
            raise ValueError(f"非法项目状态：{v}（合法值：{'/'.join(PROJECT_STATUSES)}）")
        return v


# ---------- 项目健康度（8-2 规则灯，PHASE8_PLAN §二；口径唯一来源 services/health_score.py） ----------

class HealthFact(BaseModel):
    """一条风险事实（2026-11-06 用户裁定规则灯：只认事实，不合成分数）。"""

    kind: str  # delay（阶段逾期）| conflict（资源冲突）| nodata（无法判定）| clear（无风险）
    phrase: str  # 主因短语（列表列/弹窗行直接显示）：1个阶段逾期16天 / 资源冲突3对
    detail: str  # 事实清单（详情页）：带对象名——阶段「XX」逾期 N 天（plan_end YYYY-MM-DD）
    severity: int  # 2=红（逾期 ≥7 天）1=黄（逾期 1–6 天 / 冲突 ≥3 对）0=不触发档位


class HealthStatus(BaseModel):
    """项目健康度（规则灯档位，无分数）：事实直接触发档位，当场可核验。"""

    band: str  # red（风险）| yellow（关注）| green（正常）| gray（未评估，无计划日期）
    reason: str  # 主因短语（取最严重事实；多事实同现只显示最严重一条）
    facts: list[HealthFact]
    disclaimer: str = "本评级为项目状态参考，不构成绩效考核"


class ProjectRead(ProjectBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_by: int | None = None  # 创建者 user_id
    created_at: datetime | None = None
    updated_at: datetime | None = None
    template: TemplateBrief | None = None
    phases: list[PhaseRead] = []
    is_favorite: bool = False  # 当前用户是否关注（列表接口填充）
    health: HealthStatus | None = None  # 健康度随行（8-2 规则灯，仅列表接口填充；搁置/专项 → None）


class ProjectDetail(ProjectRead):
    """项目详情：额外包含依赖关系列表。"""
    dependencies: list[DependencyRead] = []


# ---------- 甘特图数据（dhtmlxGantt 兼容格式）----------

class GanttDynamicDay(BaseModel):
    """甘特动态信息行的一个已确认日（批 决策库数据入项目视图-2026-12-18 T3，设计 §2.3）。

    字段与项目视图 dynamics 端点日行同形（设计 §2.2 六键）——圆点定位与弹窗内容由甘特数据
    单请求单源携带，前端零新增请求。"""
    timeline_day: str  # YYYY-MM-DD（圆点定位锚）
    timeline_summary: str | None = None
    key_owner: str | None = None
    mail_subject: str | None = None
    decided_at: str | None = None
    decided_by: str | None = None


class GanttTask(BaseModel):
    id: int
    text: str
    start_date: str  # YYYY-MM-DD
    duration: int  # 天
    progress: float
    parent: int  # 0 表示顶层项目行
    type: str  # "project" | "task"
    open: bool = True
    rework_count: int | None = None
    remark: str | None = None  # 阶段备注（甘特悬浮显示，SPECIAL_PROJECT §五）
    # 总览甘特扩展字段（可选、默认 None——单项目甘特端点不赋值：序列化多出 4 个 null 键，additive 无语义变化）：
    status: str | None = None  # 阶段状态（总览直接下发供着色；单项目甘特由前端从详情补）
    owner_name: str | None = None  # 项目行：负责人姓名（总览甘特列显示）
    assignee_names: str | None = None  # 阶段行：参与人姓名（总览甘特列显示）
    project_id: int | None = None  # 行归属项目 id（总览甘特点击跳详情用）
    # 动态信息行扩展（可选、默认 None——仅单项目甘特 build_gantt 注入的动态行携带：
    # 圆点定位与弹窗内容单请求单源；总览/资源甘特不消费，序列化 null 同 additive 先例）
    dynamic_days: list[GanttDynamicDay] | None = None
    # 动态行聚合排除标记（仅动态行 True；dhtmlx 项目行子行日期聚合 resetProjectDates 按
    # isUnscheduledTask 排除——不加则最早确认日早于 plan_start 时项目行条体被拉移，
    # 违背设计 §3.3「对既有行渲染逐字不变」；评审 round1 🔴#1 修复）；additive 同上先例
    unscheduled: bool | None = None


class GanttLink(BaseModel):
    id: int
    source: int
    target: int
    type: str  # "0"=FS "1"=SS "2"=FF "3"=SF
    lag: int = 0


class GanttData(BaseModel):
    data: list[GanttTask]
    links: list[GanttLink]


# ---------- 关键路径（CPM） ----------

class CriticalPathResult(BaseModel):
    """项目关键路径计算结果。"""
    critical_phase_ids: list[int]  # 关键路径上的阶段 id
    total_duration: int            # 关键路径总工期（天）
    path: list[str]                # 关键路径阶段名（按开始顺序）


# ---------- 资源负载 ----------

class WorkloadItem(BaseModel):
    project_id: int
    project_name: str
    project_owner: str | None = None  # 项目负责人（用于资源视图弹窗显示）
    phase_id: int
    phase_name: str
    plan_start: str | None
    plan_end: str | None
    status: str | None = None  # 阶段状态，用于甘特条着色
    period: list[str | None]  # [plan_start, plan_end]（兼容旧格式）
    remark: str | None = None  # 阶段备注（资源甘特悬浮显示，SPECIAL_PROJECT §五）


class ResourceWorkload(BaseModel):
    resource: dict[str, Any]  # {id, name, role}
    workloads: list[WorkloadItem]


# ---------- 资源冲突（T4） ----------

class ConflictPair(BaseModel):
    """一对冲突阶段。"""
    phase_a_id: int
    phase_a_name: str
    project_a_id: int
    project_a_name: str
    phase_b_id: int
    phase_b_name: str
    project_b_id: int
    project_b_name: str
    overlap_days: int
    # 重叠窗口起止（用户问题 1：消除影响范围提示）
    overlap_start: date
    overlap_end: date


class ResourceConflict(BaseModel):
    """某资源的全部冲突对。"""
    resource_id: int
    resource_name: str
    conflicts: list[ConflictPair]


# ---------- 冲突手动消除（CONFLICT_MODEL_V2 §2.3） ----------

class ConflictOverrideCreate(BaseModel):
    """POST /conflicts/{resource_id}/override 请求体（v2.1：按阶段消除）。"""
    phase_id: int
    reason: str  # 消除原因（必填）


class ConflictOverrideRead(BaseModel):
    """一条消除记录（GET /conflicts/overrides / POST 响应）。"""
    model_config = ConfigDict(from_attributes=True)

    id: int
    resource_id: int
    phase_id: int
    reason: str
    created_by: int | None = None
    created_at: datetime | None = None
