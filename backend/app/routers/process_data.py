"""项目过程数据汇聚 API（平台过程数据汇聚设计 §五/§六 · P2 导出 + P3 专题主数据批）。

- GET  /api/process-data/export/projects  项目清单.csv（协议 §三 9 列：项目行+阶段行 stage_no=phase_type）
- GET  /api/process-data/export/topics    专题清单.csv（协议 §三 7 列，topic_master 全行）
- GET  /api/process-data/topics/master    专题主数据列表（P3）
- POST /api/process-data/topics/master    专题录入（topic_code 重复 → 409，对齐 E2002 语义）

权限：全部 admin（用户 2026-12-11「相关功能权限仅admin」裁定）。
编码：全部 CSV = UTF-8 with BOM（协议 §三「Excel 直开」）；转义交 csv 模块（RFC 4180，
协议 §三 转义条款草案的平台侧兑现）。导出范围 = 全量含专项（is_special 不过滤——P1 批口径③）。
"""
from __future__ import annotations

import csv
import io
from datetime import date
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.deps import require_role
from app.database import get_db
from app.models import Project, TopicMaster, User
from app.schemas.process_data import TopicMasterCreate, TopicMasterOut

router = APIRouter(prefix="/api/process-data", tags=["项目过程数据汇聚"])

# 协议 §三 包契约表头（列名与列序逐字一致——inbound.HEAD_CONTRACT 同源）
HEAD_PROJECTS = ["project_no", "category", "name", "owner", "market",
                 "plan_start", "plan_end", "platform_status", "stage_no"]
HEAD_TOPICS = ["topic_code", "显示名", "判据描述", "主题词", "排除词", "发件人", "是否启用"]


def _csv_response(buf: io.StringIO, file_stem: str, download_name: str) -> Response:
    """StringIO → UTF-8 with BOM CSV 响应（BOM 手工前缀；正文经 csv 模块 RFC 4180 转义）。

    ASCII filename 位用英文词（HTTP 头 latin-1 编码约束，exports.py 同款手法）；中文名走
    RFC 5987 filename*（浏览器存盘名）。
    """
    payload = "\ufeff" + buf.getvalue()
    today = date.today().isoformat()
    quoted = quote(f"{download_name}-{today}.csv")
    return Response(
        content=payload.encode("utf-8"),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": (
                f"attachment; filename=\"{file_stem}-{today}.csv\"; "
                f"filename*=UTF-8''{quoted}"
            )
        },
    )


@router.get("/export/projects")
def export_projects_csv(
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """项目清单.csv（9 列）：项目行 stage_no 置空、阶段行 stage_no=phase_type（P1 批口径②既定）。

    全量含专项（is_special 不过滤——P1 批口径③）。阶段行 name 填阶段名、owner 填负责人串
    （契约未禁非空；包间差异对比把阶段名/负责人变化算变更，语义正确）。
    """
    buf = io.StringIO()
    w = csv.writer(buf)  # RFC 4180：QUOTE_MINIMAL 自动处理逗号/引号/换行
    w.writerow(HEAD_PROJECTS)
    projects = list(db.scalars(select(Project).order_by(Project.id)))
    for p in projects:
        # 项目行：主数据 8 列 + stage_no 空
        w.writerow([
            p.code, p.category or "", p.name, p.owner, p.market or "",
            p.plan_start.isoformat() if p.plan_start else "",
            p.plan_end.isoformat() if p.plan_end else "",
            p.status or "", "",
        ])
        # 阶段行：stage_no = phase_type（P1 批口径②）；name=阶段名、owner=负责人串
        for ph in sorted(p.phases, key=lambda x: x.sequence):
            w.writerow([
                p.code, "", ph.name,
                " ".join(a.name for a in ph.assignees) if ph.assignees else "",
                "",
                ph.plan_start.isoformat() if ph.plan_start else "",
                ph.plan_end.isoformat() if ph.plan_end else "",
                "", ph.phase_type or "",
            ])
    return _csv_response(buf, "projects", "项目清单")


@router.get("/export/topics")
def export_topics_csv(
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """专题清单.csv（7 列）：topic_master 全行；多值字段「｜」分隔（本机 anchor_pool 拆分契约）。"""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(HEAD_TOPICS)
    rows = list(db.scalars(select(TopicMaster).order_by(TopicMaster.id)))
    for t in rows:
        w.writerow([
            t.topic_code, t.display_name, t.criteria_desc,
            t.keywords or "", t.exclude_words or "", t.senders or "",
            "是" if t.enabled else "否",
        ])
    return _csv_response(buf, "topics", "专题清单")


@router.get("/topics/master", response_model=list[TopicMasterOut])
def list_topic_master(
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """专题主数据列表（P3 子页 2 底部折叠区数据源）。"""
    return list(db.scalars(select(TopicMaster).order_by(TopicMaster.id)))


@router.post("/topics/master", response_model=TopicMasterOut, status_code=201)
def create_topic_master(
    payload: TopicMasterCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """专题录入（P3 弹窗）：topic_code 唯一——重复拒 409（对齐协议 E2002 语义，一个码一个语义）。

    并发兜底（round1#5）：查重与插入非原子，同码并发第二请求落到 unique 约束时
    IntegrityError 转同款 409（语义与先行 select 查重一致）。
    """
    code = payload.topic_code.strip()
    dup = db.scalar(select(TopicMaster).where(TopicMaster.topic_code == code))
    if dup is not None:
        raise HTTPException(status_code=409, detail=f"专题码重复：{code}（一个码一个语义，请换码或编辑既有专题）")
    row = TopicMaster(
        topic_code=code,
        display_name=payload.display_name.strip(),
        criteria_desc=payload.criteria_desc.strip(),
        keywords=payload.keywords.strip(),
        exclude_words=payload.exclude_words.strip(),
        senders=payload.senders.strip(),
        enabled=payload.enabled,
        created_by=user.id,
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail=f"专题码重复：{code}（一个码一个语义，请换码或编辑既有专题）") from exc
    db.refresh(row)
    return row
