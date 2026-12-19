"""决策库已确认面组装单源（批 决策库数据入项目视图-2026-12-18 T1，需求 R1「同一读数，不另立口径」）。

决策库卡（/api/process-data/archive 端点）与项目视图动态读数出自同一组公开函数：
- archived_project_cards(db) / archived_topic_cards(db)：决策库卡列表组装（原 archive 端点函数体内联
  逻辑整体迁入——confirm 日过滤 + 否决出清 + 卡面名称/状态权威 + 本机确认卡语义，响应逐元素同形，
  既有 pytest 面钉住零行为变化）；
- project_dynamics(db, project)：按项目编号取单项目读数（项目视图 dynamics 端点用），
  编号不在决策库 → 空形状（R3 零痕迹）。

决策态权威源 = aggregation_decisions 账本经 delivery_current._overlay_decision 覆盖进合并行；
退出排除在 delivery_current.removed_codes（复活语义）。四辅助自 routers/process_data.py 迁入
（clean_reject_display / card_name_status / merged_day_out / reject_targets，公开名——
待审卡端点同消费），端点侧薄壳调用。待审卡组装（pending_project_cards / pending_topic_cards）
同批迁入：archive/projects/topics 三端点薄壳化的落点（批档机读清单 ≤800 行目标）。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AggregationDecision, Project
from app.services import delivery_current


def reject_targets(db: Session) -> set:
    """账本里有 reject 记录的 (target_type, target_code) 集——被否决日的行随下批消失后，
    卡是否含被拒内容仍须由此判定（否决出清 2026-12-16 ③ 的账本感知面）。"""
    return {(d.target_type, d.target_code) for d in db.scalars(
        select(AggregationDecision).where(AggregationDecision.decision == "reject"))}


def clean_reject_display(rows: list, latest_dynamic: str, has_reject: bool = False):
    """否决出清（用户 2026-12-16 ③「否决的数据不要再在专题内或项目内的最新动态显示」）。

    否决日行内容不上屏（decision=reject 行清 summary/subject/owner，决策角标仍显）；
    有否决的卡（可见否决行 ∥ 账本 reject 记录）「最新动态」取最新未否决日单句（不拼接多日——
    形态对齐原单日摘要，自由文本无法摘除被拒片段，重建是唯一可靠口径）；无否决卡原样返回。
    """
    if not has_reject and not any(r.get("decision") == "reject" for r in rows):
        return rows, latest_dynamic
    out = []
    for r in rows:
        if r.get("decision") == "reject":
            r = dict(r)
            r["timeline_summary"] = ""
            r["mail_subject"] = ""
            r["key_owner"] = ""
        out.append(r)
    keep = [r for r in rows if r.get("decision") != "reject"]
    # 形态对齐原 latest_dynamic（单日摘要）：取最新一个未否决日，不拼接多日（评审 round1 #1）
    newest = max((r for r in keep if r.get("timeline_summary")),
                 key=lambda x: x.get("timeline_day") or "", default=None)
    return out, (newest.get("timeline_summary") if newest else "")


def merged_day_out(t: dict) -> dict:
    """合并行 → 端点响应行（批 #72 E4：形状 = 现行端点响应，合并层内部批号键不透出）。
    专题行带 confirm_status（同旧 _topic_timeline_out 形），项目行不带（同旧 _project_timeline_out 形）。"""
    out = {k: t.get(k) for k in ("timeline_day", "timeline_summary", "key_owner",
                                 "mail_subject", "message_ids", "decision",
                                 "decided_at", "decided_by")}
    if "confirm_status" in t:
        out["confirm_status"] = t.get("confirm_status")
    return out


def card_name_status(card: dict, p) -> tuple:
    """卡面名称/状态取法（批 #73 T6，用户裁定①「平台下发清单为权威」+ 裁定③「都要显示」）：
    平台 `project` 主数据行优先（主数据权威在平台侧，显示面跟着权威走，不再依赖本机快照）；
    主数据无此行/字段空白 → 退合并层有效快照（delivery_current 已按「空值不覆盖非空值」聚合
    历史批次）。#73 的两处缺陷形态——空名卡与陈旧状态卡——都是「卡片显示依赖本机快照」的产物。"""
    _dn = card.get("display_name") or ""
    _ds = card.get("display_status") or ""
    if p is not None:
        nm = (p.name or "").strip()
        st = (p.status or "").strip()
        return (nm or _dn), (st or _ds)
    return _dn, _ds


def archived_project_cards(db: Session) -> list:
    """决策库项目卡组装（archive 端点响应 projects 元素逐字段同形；迁入自原端点函数体）。

    confirm 日过滤 + 否决出清 + 卡面名称/状态权威 + confirmed_by/at 取最新 decided_at 全部内聚在此。
    """
    merged = delivery_current.merged_projects(db)
    rej_targets = reject_targets(db)   # 否决出清账本感知（2026-12-16 ③）：决策库卡最新动态同口径重建
    codes = [c["project"].project_no for c in merged
             if any(t["decision"] == "confirm" for t in c["timelines"])]
    pmap = {p.code: p for p in db.scalars(select(Project).where(Project.code.in_(codes)))} if codes else {}
    projects = []
    for card in merged:
        r = card["project"]
        days = [merged_day_out(t) for t in card["timelines"] if t["decision"] == "confirm"]
        if not days:
            continue
        p = pmap.get(r.project_no)
        latest = max(days, key=lambda x: x.get("decided_at") or "")
        _rows, dyn = clean_reject_display(days, r.latest_dynamic,
                                          has_reject=("project", r.project_no) in rej_targets)
        _nm, _st = card_name_status(card, p)   # 批 #73 T6：决策库同口径（名称/状态以平台主数据为准）
        projects.append({
            "project_no": r.project_no, "project_name": _nm,
            "platform_status": _st, "current_stage": r.current_stage,
            "latest_dynamic": dyn, "email_count": r.email_count,
            "plan_start": p.plan_start.isoformat() if p and p.plan_start else None,
            "plan_end": p.plan_end.isoformat() if p and p.plan_end else None,
            "confirmed_by": latest.get("decided_by"), "confirmed_at": latest.get("decided_at"),
            "timelines": _rows,
        })
    return projects


def archived_topic_cards(db: Session) -> list:
    """决策库专题卡组装（archive 端点响应 topics 元素逐字段同形；迁入自原端点函数体）。

    confirm 日过滤 + 本机确认卡（local_confirmed）语义 + 否决出清全部内聚在此。
    """
    rej_targets = reject_targets(db)
    topics = []
    for card in delivery_current.merged_topics(db):
        r = card["topic"]
        days = [merged_day_out(t) for t in card["timelines"] if t["decision"] == "confirm"]
        # 本机确认卡（批 #71，用户两问②）：local_confirmed 终态不经平台决策、无 confirm 日，
        # 但属「已确认数据」（设计 §四决策库定位）——入决策库展示（角标「系统端已人工审核通过」）；
        # 此前 #69 口径界定为两侧均不显示，专题信息在平台无任何可见面。
        local_card = (r.confirm_status == "local_confirmed") and not days
        if not days and not local_card:
            continue
        if local_card:
            days = [merged_day_out(t) for t in card["timelines"]]
            confirmed_by = confirmed_at = None
        else:
            latest = max(days, key=lambda x: x.get("decided_at") or "")
            confirmed_by, confirmed_at = latest.get("decided_by"), latest.get("decided_at")
        _rows, dyn = clean_reject_display(days, r.latest_dynamic,
                                          has_reject=("topic", r.topic_code) in rej_targets)
        topics.append({
            "topic_code": r.topic_code, "topic_name": r.topic_name,
            "latest_dynamic": dyn, "email_count": r.email_count,
            "confirm_status": r.confirm_status,
            "confirmed_by": confirmed_by, "confirmed_at": confirmed_at,
            "timelines": _rows,
        })
    return topics


def pending_project_cards(db: Session) -> list:
    """待审项目卡组装（/api/process-data/projects 端点响应 projects 元素逐字段同形；迁入自原端点函数体）。

    卡行集来自合并层：每项目取最新出现批次卡级字段 + 每（项目, 日）最新批日行 + 账本决策覆盖 +
    退出排除；全部可审日决策完 → 卡整体从汇聚页消失（零时间线卡保留展示）。
    """
    merged = delivery_current.merged_projects(db)
    rej_targets = reject_targets(db)   # 否决出清账本感知（2026-12-16 ③）
    codes = [c["project"].project_no for c in merged]
    pmap = {p.code: p for p in db.scalars(select(Project).where(Project.code.in_(codes)))} if codes else {}
    out = []
    for card in merged:
        r = card["project"]
        tls_out = [merged_day_out(t) for t in card["timelines"]]
        # 全部可审日决策完 → 卡整体从汇聚页消失（设计 §2.2 交互；项目行可审日=全部日）。
        # 零时间线卡保留展示（按 P4 形态显示「暂无时间线」）——消失条件只覆盖「有可审日且全已决策」。
        if tls_out and not any(t["decision"] is None for t in tls_out):
            continue
        p = pmap.get(r.project_no)
        tls_out, dyn = clean_reject_display(tls_out, r.latest_dynamic,
                                            has_reject=("project", r.project_no) in rej_targets)  # 否决出清（2026-12-16 ③）
        _nm, _st = card_name_status(card, p)   # 批 #73 T6：名称/状态以平台主数据为权威源
        out.append({
            "project_no": r.project_no, "project_name": _nm,
            "platform_status": _st, "current_stage": r.current_stage,
            "latest_dynamic": dyn, "email_count": r.email_count,
            "plan_start": p.plan_start.isoformat() if p and p.plan_start else None,
            "plan_end": p.plan_end.isoformat() if p and p.plan_end else None,
            "timelines": tls_out,
        })
    return out


def pending_topic_cards(db: Session) -> list:
    """待审专题卡组装（/api/process-data/topics 端点响应 topics 元素逐字段同形；迁入自原端点函数体）。

    同构（专题码 /（码, 日））；可审日 = confirm_status=auto 的日，无待审日即退场。
    """
    rej_targets = reject_targets(db)   # 否决出清账本感知（2026-12-16 ③）
    out = []
    for card in delivery_current.merged_topics(db):
        r = card["topic"]
        tls_out = [merged_day_out(t) for t in card["timelines"]]
        # 可审日 = confirm_status=auto 的日（交付面 confirm_status 为专题级——协议 §十 timelines[] 无日级字段）；
        # 无待审日即退场（用户 2026-12-16 ③裁定「审核中内容是我已经确认过的，按规则不应该显示在这」）：
        # 零可审日的终态卡与「全部可审日已决策」同口径消失（设计 §2.2 交互）——确认日已在决策库展示。
        reviewable = [t for t in tls_out if t.get("confirm_status") == "auto"]
        if not any(t["decision"] is None for t in reviewable):
            continue
        tls_out, dyn = clean_reject_display(tls_out, r.latest_dynamic,
                                            has_reject=("topic", r.topic_code) in rej_targets)  # 否决出清（2026-12-16 ③）
        out.append({
            "topic_code": r.topic_code, "topic_name": r.topic_name,
            "latest_dynamic": dyn, "email_count": r.email_count,
            "confirm_status": r.confirm_status,
            "timelines": tls_out,
        })
    return out


# 项目视图动态读数端点响应日行键（设计 §2.2：弹窗字段原样，message_ids/decision 不出项目视图）
_DYNAMIC_DAY_KEYS = ("timeline_day", "timeline_summary", "key_owner",
                     "mail_subject", "decided_at", "decided_by")


def project_dynamics(db: Session, project) -> dict:
    """单项目动态读数（GET /api/projects/{id}/dynamics，设计 §2.1/§2.2）。

    项目对齐键 = 编号（R2：project.code ↔ 决策库 project_no）；读数出自 archived_project_cards(db)
    同一函数（R1 单源）；编号不在决策库 / 卡无已确认日 → 空形状（R3：200 + 空串 + 空列表，
    不用错误码表达「无数据」）。
    """
    for card in archived_project_cards(db):
        if card["project_no"] != project.code:
            continue
        days = [{k: t.get(k) for k in _DYNAMIC_DAY_KEYS} for t in card["timelines"]]
        return {"latest_dynamic": card["latest_dynamic"] or "", "days": days}
    return {"latest_dynamic": "", "days": []}
