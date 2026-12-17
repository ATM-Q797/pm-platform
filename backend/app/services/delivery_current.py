"""跨批合并查询层（批 #72 E4，设计档《增量运算与增量同步架构》§5.2 · 平台侧）。

delivery_* 五表保留为批次账本：同批重拉先清该批行（幂等）、历史批次行零删除——本层在账本之上
给出「当前真值」读数，三个视图端点（projects / topics / archive）与决策提交端点共用，
页面不再只读最新批（上一批项目随下一批消失的机制落点 = 旧 `_latest_delivery_batch` 读取面，已退役）。

合并规则（§5.2 表，逐条）：
- 项目卡：每 project_no 取最新出现批次的卡级字段；
- 项目日行：每（project_no, timeline_day）取最新批版本；
- 专题卡 / 专题日行：同构（topic_code /（topic_code, timeline_day））；
- 决策态：aggregation_decisions 账本为权威源，按（target_type, target_code, timeline_day）覆盖到
  合并行——timeline 行 decision 三列保留列位不写入（_backfill_decisions 批内回填退役）；
  账本 upsert「同日全新邮件重置 pending」既有语义保留（topic reject 行带新 message_ids 时不覆盖）；
- 退出排除（审计 round1 🟡#5 复活语义，父侧裁定）：delivery_removals 事件账本（append-only）——
  removed 且其后无任何新批次交付行才排除；项目翻案重开随新批重新交付即恢复可见
  （用户核心裁定「数据不能丢、增量累积」），未复活退出项仍持久隐藏、不随查询重算。

输出形状 = 现行三端点响应形状（前端零改动）；否决出清（reject 不上屏）由端点层
_clean_reject_display 语义平移继续生效。
"""
from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    AggregationDecision,
    DeliveryBatch,
    DeliveryProject,
    DeliveryProjectTimeline,
    DeliveryRemoval,
    DeliveryTopic,
    DeliveryTopicTimeline,
)


def _msg_ids(v: str | None) -> list:
    """message_ids JSON 串 → list。损坏输入显式抛错，不折空集——本读数喂
    _overlay_decision 专题否决「同日全新邮件重置 pending」判（new−old）：静默空集会把
    本应重开的新待审日错判成否决照套（advisor r1 🟡#4 业务门：损坏数据必须失败）。"""
    out = json.loads(v if v not in (None, "") else "[]")
    if not isinstance(out, list):
        raise ValueError("message_ids 非数组形态（delivery 落库面损坏）：%r" % (str(v)[:80],))
    return [str(x) for x in out]


def removed_codes(db: Session, entity: str = "project") -> set:
    """当前隐藏集（§5.2 退出行 + 审计 round1 🟡#5 复活语义，父侧裁定）：removed 且其后无任何
    新批次交付行才排除——项目翻案重开随新批重新交付即恢复可见（用户核心裁定
    「数据不能丢、增量累积」）；未复活退出项仍持久隐藏（退出事实不随查询重算）。
    排序尺 = delivery_batches.id（插入序 = 批次序）；removal 批号不在账本（孤儿行防御）按 rank 0
    计，其后任何交付行即复活；同批交付行（rank 相等）不复活——「其后」严格后批。"""
    rank = {b.batch_id: b.id for b in db.scalars(select(DeliveryBatch))}
    rm_rank: dict = {}
    for r in db.scalars(select(DeliveryRemoval).where(DeliveryRemoval.entity == entity)):
        cur = rank.get(r.batch_id, 0)
        if r.code not in rm_rank or cur > rm_rank[r.code]:
            rm_rank[r.code] = cur
    if not rm_rank:
        return set()
    rows = db.execute(
        select(DeliveryProject.project_no, DeliveryProject.batch_id)
        .where(DeliveryProject.project_no.in_(list(rm_rank)))).all()
    revived = {pno for pno, bid in rows if rank.get(bid, 0) > rm_rank.get(pno, 0)}
    return {code for code in rm_rank if code not in revived}


def decisions_index(db: Session) -> dict:
    """决策账本索引（§5.2 决策态）：(target_type, target_code, timeline_day) → 账本行。"""
    return {(d.target_type, d.target_code, d.timeline_day): d
            for d in db.scalars(select(AggregationDecision))}


def _overlay_decision(kind: str, code: str, row: dict, decs: dict) -> dict:
    """账本权威覆盖（§5.2）：合并行的 decision 三列读数改由账本现行决策承载。

    「同日全新邮件重置 pending」既有语义保留：topic reject 账本行的 message_ids 不含
    合并行新出现的 message_id 时，该日视为新待审（不覆盖 reject）。
    """
    d = decs.get((kind, code, row["timeline_day"]))
    if d is None:
        return row
    if kind == "topic" and d.decision == "reject":
        old = set(_msg_ids(d.message_ids))
        new = set(row["message_ids"])
        if new - old:
            return row                      # 全新邮件 → 新待审日，不回填否决（现行语义平移）
    row = dict(row)
    row["decision"] = d.decision
    row["decided_at"] = d.decided_at.isoformat() if d.decided_at else None
    row["decided_by"] = d.decided_by
    return row


def merged_projects(db: Session) -> list:
    """项目卡合并行集：卡级字段取最新出现批次，日行每（project_no, day）取最新批版本，
    账本决策覆盖，退出未复活项目排除（复活语义：removed 且其后无新批交付行才隐藏）。
    返回 [{"project": <行>, "timelines": [<dict>…]}]。"""
    removed = removed_codes(db)
    decs = decisions_index(db)
    out = []
    proj_rows = list(db.scalars(select(DeliveryProject).order_by(DeliveryProject.id)))
    latest: dict = {}
    # 快照有效名/态（批 #73 T6）：最新批胜出但**空值不覆盖非空值**（#73 诊断的空名快照盖掉
    # 好名的路径封堵）；端点再叠加平台 project 主数据优先（用户裁定①「平台下发清单为权威」）。
    # 只在输出 dict 里带 display_* 键，不写回 ORM 行（合并层对账本零突变）。
    eff_name: dict = {}
    eff_status: dict = {}
    for r in proj_rows:                     # 按 id 升序遍历，后写胜出 = 最新出现批次
        latest[r.project_no] = r
        if (r.project_name or "").strip():
            eff_name[r.project_no] = r.project_name
        if (r.platform_status or "").strip():
            eff_status[r.project_no] = r.platform_status
    for no, r in latest.items():
        if no in removed:
            continue
        days: dict = {}
        for t in db.scalars(select(DeliveryProjectTimeline)
                            .where(DeliveryProjectTimeline.project_no == no)
                            .order_by(DeliveryProjectTimeline.id)):
            days[t.timeline_day] = t        # 后写胜出 = 最新批版本
        tls = []
        for t in days.values():
            tls.append(_overlay_decision("project", no, {
                "timeline_day": t.timeline_day, "timeline_summary": t.timeline_summary,
                "key_owner": t.key_owner, "mail_subject": t.mail_subject,
                "message_ids": _msg_ids(t.message_ids),
                "decision": None, "decided_at": None, "decided_by": None,
                # 保留批号供排查读数（响应形状不含——端点层不透出）
                "_source_batch": t.batch_id,
            }, decs))
        tls.sort(key=lambda x: x["timeline_day"], reverse=True)
        out.append({"project": r, "timelines": tls,
                    "display_name": eff_name.get(no, r.project_name or ""),
                    "display_status": eff_status.get(no, r.platform_status or "")})
    out.sort(key=lambda x: x["project"].id)
    return out


def merged_topics(db: Session) -> list:
    """专题卡合并行集（同构）：卡级字段最新批，日行每（topic_code, day）最新批版本，
    账本决策覆盖（含「同日全新邮件重置 pending」）。返回 [{"topic": <行>, "timelines": [<dict>…]}]。"""
    decs = decisions_index(db)
    out = []
    topic_rows = list(db.scalars(select(DeliveryTopic).order_by(DeliveryTopic.id)))
    latest: dict = {}
    for r in topic_rows:
        latest[r.topic_code] = r
    for code, r in latest.items():
        days: dict = {}
        for t in db.scalars(select(DeliveryTopicTimeline)
                            .where(DeliveryTopicTimeline.topic_code == code)
                            .order_by(DeliveryTopicTimeline.id)):
            days[t.timeline_day] = t
        tls = []
        for t in days.values():
            tls.append(_overlay_decision("topic", code, {
                "timeline_day": t.timeline_day, "timeline_summary": t.timeline_summary,
                "mail_subject": t.mail_subject, "key_owner": t.key_owner,
                "confirm_status": t.confirm_status,
                "message_ids": _msg_ids(t.message_ids),
                "decision": None, "decided_at": None, "decided_by": None,
                "_source_batch": t.batch_id,
            }, decs))
        tls.sort(key=lambda x: x["timeline_day"], reverse=True)
        out.append({"topic": r, "timelines": tls})
    out.sort(key=lambda x: x["topic"].id)
    return out


def find_merged_project_day(db: Session, project_no: str, day: str):
    """合并行集定位（决策提交端点写路径，§5.2）：（project_no, day）的最新批版本，含账本覆盖。"""
    for card in merged_projects(db):
        if card["project"].project_no == project_no:
            for t in card["timelines"]:
                if t["timeline_day"] == day:
                    return t
    return None


def find_merged_topic_day(db: Session, topic_code: str, day: str):
    """合并行集定位（专题侧同构）。"""
    for card in merged_topics(db):
        if card["topic"].topic_code == topic_code:
            for t in card["timelines"]:
                if t["timeline_day"] == day:
                    return t
    return None
