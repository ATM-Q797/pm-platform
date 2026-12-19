"""甘特图数据组装。

把一个项目的 phases + dependencies 转换为 dhtmlxGantt 兼容格式。
- 顶层一条 type=project 的项目行（id 取负数避免与 phase 冲突，parent=0）
- 每个阶段一条 type=task 的行，parent 指向项目行
- links 由 dependency 生成，type 映射：FS→"0" SS→"1" FF→"2" SF→"3"
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Dependency, Phase, Project
from app.schemas import GanttData, GanttDynamicDay, GanttLink, GanttTask
from app.services.project_dynamics import project_dynamics

# dhtmlxGantt link type 映射
_LINK_TYPE_MAP = {"FS": "0", "SS": "1", "FF": "2", "SF": "3"}


def _diff_days(start: date | None, end: date | None) -> int:
    """两个日期间隔天数；任一为空返回 1（dhtmlx 至少需要 1 天）。"""
    if not start or not end:
        return 1
    delta = (end - start).days
    return delta if delta > 0 else 1


def build_gantt(db: Session, project_id: int) -> GanttData | None:
    project = db.get(Project, project_id)
    if project is None:
        return None

    # 项目行 id 用负数，避免与 phase.id（从 1 自增）冲突；dhtmlxGantt 只要求唯一。
    project_row_id = -project_id

    # 项目整体进度：取各阶段 progress 的平均
    phases = project.phases
    avg_progress = (sum(p.progress for p in phases) / len(phases) / 100.0) if phases else 0.0

    tasks: list[GanttTask] = [
        GanttTask(
            id=project_row_id,
            text=project.name,
            start_date=project.plan_start.isoformat() if project.plan_start else date.today().isoformat(),
            duration=_diff_days(project.plan_start, project.plan_end),
            progress=round(avg_progress, 2),
            parent=0,
            type="project",
            open=True,
        )
    ]

    # 动态信息行（批 决策库数据入项目视图-2026-12-18 T3，设计 §2.3）：该项目在决策库有 ≥1 个
    # 已确认日时注入——位置紧随项目行、先于全部阶段行（树形渲染天然「项目主行之下、阶段之上」，AC4）；
    # id 取负数十亿区段 -(10**9 + project_id)（与项目行 -project_id、阶段行正 phase.id 零冲突）；
    # dynamic_days 携全部已确认日详情（圆点定位与弹窗内容单请求单源）。读数出自组装单源
    # project_dynamics（R1 与 /archive 同一读数）；无已确认数据 → 不注入（AC8 数据侧零痕迹）。
    # unscheduled=True（评审 round1 🔴#1）：dhtmlx 把项目行子行日期聚合进项目条
    # （resetProjectDates @ onBeforeRefreshAll）——不排除则最早确认日早于 plan_start 时
    # 项目行条体被拉移，违背设计 §3.3「对既有行渲染逐字不变」；unscheduled 行被聚合器
    # isUnscheduledTask 分支排除，行节点照常渲染（圆点锚定不受影响），条本就隐形（§3.2）。
    dyn = project_dynamics(db, project)
    if dyn["days"]:
        tasks.append(
            GanttTask(
                id=-(10**9 + project_id),
                text="动态信息",
                start_date=min(d["timeline_day"] for d in dyn["days"]),  # 最早确认日（行条几何不被消费，仅作行载体）
                duration=1,  # dhtmlx 至少 1 天
                progress=0,
                parent=project_row_id,
                type="task",
                open=True,
                unscheduled=True,
                dynamic_days=[GanttDynamicDay(**d) for d in dyn["days"]],
            )
        )

    for ph in sorted(phases, key=lambda p: p.sequence):
        start = ph.plan_start or ph.actual_start
        end = ph.plan_end or ph.actual_end
        tasks.append(
            GanttTask(
                id=ph.id,
                text=ph.name,
                start_date=start.isoformat() if start else date.today().isoformat(),
                duration=_diff_days(start, end),
                progress=round(ph.progress / 100.0, 2),
                parent=project_row_id,
                type="task",
                open=True,
                rework_count=ph.rework_count,
                remark=ph.remark,  # 甘特悬浮显示备注（SPECIAL_PROJECT §五）
            )
        )

    # 依赖关系 → links（取该项目的所有 dependency）
    dep_rows = db.execute(
        select(Dependency).join(Phase, Dependency.from_phase_id == Phase.id).where(Phase.project_id == project_id)
    ).scalars().all()

    links = [
        GanttLink(
            id=d.id,
            source=d.from_phase_id,
            target=d.to_phase_id,
            type=_LINK_TYPE_MAP.get(d.type, "0"),
            lag=d.lag_days,
        )
        for d in dep_rows
    ]

    return GanttData(data=tasks, links=links)


def build_overview_gantt(db: Session, projects: list[Project]) -> GanttData:
    """进行中项目总览甘特数据（项目总览甘特批 2026-11-19）。

    id 约定与 build_gantt 相同：项目行取负 id（-project_id）、阶段行用 phase.id，
    多项目拼接天然不冲突。与单项目甘特的差异：
    - 项目行默认收起（open=False），展开可见阶段子行
    - 行携带 status/owner_name/assignee_names/project_id（前端着色与跳转依赖）
    - 依赖连线跨项目一并下发（phase.id 全局唯一，展开后有箭头，与详情甘特一致）
    日期兜底与 build_gantt 同：无日期行用今天 + duration 1（dhtmlx 至少 1 天）。
    """
    project_ids = [p.id for p in projects]
    if not project_ids:
        return GanttData(data=[], links=[])

    # 两条批量查询取全部数据（避免逐项目查询 N+1）
    phase_rows = list(db.scalars(
        select(Phase)
        .where(Phase.project_id.in_(project_ids))
        .order_by(Phase.project_id, Phase.sequence)
    ).all())
    dep_rows = list(db.execute(
        select(Dependency)
        .join(Phase, Dependency.from_phase_id == Phase.id)
        .where(Phase.project_id.in_(project_ids))
    ).scalars().all())

    tasks: list[GanttTask] = []
    today_iso = date.today().isoformat()
    for project in projects:
        row_id = -project.id
        phases = [ph for ph in phase_rows if ph.project_id == project.id]
        avg_progress = (sum(ph.progress for ph in phases) / len(phases) / 100.0) if phases else 0.0
        tasks.append(GanttTask(
            id=row_id,
            text=project.name,
            start_date=project.plan_start.isoformat() if project.plan_start else today_iso,
            duration=_diff_days(project.plan_start, project.plan_end),
            progress=round(avg_progress, 2),
            parent=0,
            type="project",
            open=False,
            owner_name=project.owner,
            project_id=project.id,
        ))
        for ph in phases:
            start = ph.plan_start or ph.actual_start
            end = ph.plan_end or ph.actual_end
            tasks.append(GanttTask(
                id=ph.id,
                text=ph.name,
                start_date=start.isoformat() if start else today_iso,
                duration=_diff_days(start, end),
                progress=round(ph.progress / 100.0, 2),
                parent=row_id,
                type="task",
                open=True,
                rework_count=ph.rework_count,
                remark=ph.remark,
                status=ph.status,
                assignee_names="、".join(a.name for a in ph.assignees) or None,
                project_id=project.id,
            ))

    links = [
        GanttLink(
            id=d.id,
            source=d.from_phase_id,
            target=d.to_phase_id,
            type=_LINK_TYPE_MAP.get(d.type, "0"),
            lag=d.lag_days,
        )
        for d in dep_rows
    ]
    return GanttData(data=tasks, links=links)
