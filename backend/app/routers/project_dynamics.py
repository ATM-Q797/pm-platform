"""项目视图动态读数端点（批 决策库数据入项目视图-2026-12-18 T2，设计 §2.2）。

GET /api/projects/{project_id}/dynamics：单项目「最新动态 + 全部已确认日」一次往返；
读数出自组装单源 services/project_dynamics.project_dynamics（R1 与 /api/process-data/archive 同一读数）。

权限：get_current_user + check_special_project_access（R4 与同族 gantt / health 端点同锁）；
项目不存在 → 404；无已确认数据 → 200 + 空形状（R3：latest_dynamic 空串、days 空列表，
不用错误码表达「无数据」）。挂在 /api/projects 前缀下 = reporter 只读门放行面
（main.py _REPORT_READ_PREFIXES），详情下钻链路天然可达。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.deps import check_special_project_access, get_current_user
from app.database import get_db
from app.models import Project, User
from app.services.project_dynamics import project_dynamics

router = APIRouter(prefix="/api/projects", tags=["项目"])


@router.get("/{project_id}/dynamics")
def get_project_dynamics(
    project_id: int,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """单项目动态读数（US1 概览「最新动态」行数据源）。

    响应恒 200 + `{"latest_dynamic": <str>, "days": [{timeline_day, timeline_summary,
    key_owner, mail_subject, decided_at, decided_by}]}`；days 与决策库卡时间线同序
    （timeline_day 倒序）；编号不在决策库 / 无已确认数据 → 空形状（R3 零痕迹）。
    """
    project = db.get(Project, project_id)
    if project is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    # 读端点与同族一致（get_project/gantt/health/critical-path 仅专项隔离——评审 #80 先例）
    check_special_project_access(project, user)
    return project_dynamics(db, project)
