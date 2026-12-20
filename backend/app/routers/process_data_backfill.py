"""数据回填下发路由（批 #87 长度处置外移 · 端点路径/行为/契约零变化）。

外移来源 = backend/app/routers/process_data.py 的 backfill 域（backfill_send + _backfill_pack，
原档 800 行越 800 收口线，批档 §2 机读清单分拆方案）：本批把回填域整体搬出，process_data.py
收敛到同步链受理/轮询/组装面。约束（批档 §2）：共享 helper（ensure_migrated / httpx /
_latest_delivery_batch / _card_name_status）经 `process_data` 模块**属性**访问（晚绑定）——
既有 monkeypatch 型用例（monkeypatch.setattr(pd, "ensure_migrated", …) /
monkeypatch.setattr(pd.httpx, "post", …)）不破；判据与文案逐字平移，零语义改动。
"""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import require_role
from app.database import get_db
from app.models import DeliveryBatch, Project, SyncEndpoint, User
from app.schemas.sync_endpoint import SyncSendRequest
from app.services import delivery_current
from app.services.project_dynamics import card_name_status as _card_name_status
from app.routers import process_data as _pd

router = APIRouter(prefix="/api/process-data", tags=["项目过程数据汇聚"])


def _backfill_pack(db: Session) -> dict:
    """平台「当前真值」→ 回填包（批 #74 B1，评审 round-1 #1/#7 修正）。

    否决日整行剔除（含 message_ids）：合并行 decision 键即账本覆盖结果（#72 §5.2），
    reject 日不进包——回填的语义是「本机恢复平台**当前判定面**」；被平台否决的内容若随包回灌，
    物化会把已否决挂接重新插成 platform_confirmed，而重置后本机 decision_log 已空、再无归因面
    可撤（R8 业务门回退 + 同 #68③「否决内容不上屏」延伸到数据回传面）。topic「同日全新邮件
    重置 pending」语义已在 overlay 消化——decision=None 的新待审日正常入包。skipped_rejected
    计数随回执上浮不静默。
    来源口径（评审 round-1 #7）：包 = 跨批合并全量，source_batch 只是最新落账批号，另携
    batch_count 供两面如实呈现「账本 N 批合并」。
    覆盖面边界（评审 round-1 #4，需求档 §3）：退出未复活项与「已完成不推送」项不在合并可见面，
    同样不在包内（交付面既有裁定，非回填新增行为）。
    只带本机物化所需字段——快照无邮件正文，回填恢复的是判定与摘要，不是邮件本体
    （边界见批档 §1 用户确认）。名称/状态取 #73 T6 权威口径（_card_name_status）。"""
    latest = _pd._latest_delivery_batch(db)
    n_batches = db.scalar(select(func.count()).select_from(DeliveryBatch)) or 0
    skipped = 0

    def _kept_days(rows):
        nonlocal skipped
        out = []
        for t in rows:
            if t.get("decision") == "reject":
                skipped += 1
                continue
            out.append({"timeline_day": t["timeline_day"],
                        "timeline_summary": t.get("timeline_summary") or "",
                        "key_owner": t.get("key_owner") or "",
                        "mail_subject": t.get("mail_subject") or "",
                        "message_ids": t.get("message_ids") or []})
        return out

    mp = delivery_current.merged_projects(db)
    codes = [c["project"].project_no for c in mp]
    pmap = {p.code: p for p in db.scalars(select(Project).where(Project.code.in_(codes)))} if codes else {}
    projects = []
    for card in mp:
        r = card["project"]
        nm, st = _card_name_status(card, pmap.get(r.project_no))
        projects.append({"project_no": r.project_no, "project_name": nm,
                         "platform_status": st, "timelines": _kept_days(card["timelines"])})
    topics = []
    for card in delivery_current.merged_topics(db):
        r = card["topic"]
        topics.append({"topic_code": r.topic_code, "topic_name": r.topic_name,
                       "confirm_status": r.confirm_status, "timelines": _kept_days(card["timelines"])})
    return {"source_batch": latest.batch_id if latest else "",
            "batch_count": n_batches,
            "skipped_rejected": skipped,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "projects": projects, "topics": topics}


@router.post("/backfill-send")
def backfill_send(
    payload: SyncSendRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """数据回填下发（批 #74 B1，用户 2026-12-17 指令「在对接配置页对接id所对应的行都增加一个数据回填
    按钮，点击即下发平台端数据到本地端」）：取平台当前真值包 → POST 本机 /api/platform/backfill →
    本机落独立暂存 data/backfill/pack.json（不即时改写判定面）。方向与 S4 交付相反（平台→本机）。
    不触发本机运算（与 sync-send 的 compute 不同），故 60s 短超时。
    dry_run=True 组包 + 平台两道拒发门同判预检后回计数（本机接收面终门按 apply-可物化尺另判，
    预检通过不保证放行，#77 R1 #5）、零 POST（round-5 #2：兑现 SyncSendRequest.dry_run，
    不读该键会让「预览」造成真下发覆盖本机暂存——空壳门同损害面的新入口）。
    response_model 有意不设（round-5 #9，同 #73 sync_endpoint 零扩面裁定）：receipt 透传本机
    原文，建模反扩契约面；契约前端单源 syncEndpoints.ts BackfillSendResult。"""
    migrate_err = _pd.ensure_migrated(db)  # round-5 #3（同 sync_send round-1 #3 先例）：旧单行配置直连也先迁移
    if payload.endpoint_id is not None:
        row = db.get(SyncEndpoint, payload.endpoint_id)
        if row is None:
            raise HTTPException(status_code=404, detail=f"指定端点不存在：{payload.endpoint_id}")
    else:
        row = db.scalar(select(SyncEndpoint).where(SyncEndpoint.enabled.is_(True)).order_by(SyncEndpoint.id))
        if row is None:
            # round-5 #3（同 sync_send 形）：全停用 ≠ 没建过标识；迁移受阻病根上浮顶替文案
            any_endpoint = db.scalar(select(SyncEndpoint.id).limit(1))
            detail = ("全部对接实例已停用——到「对接配置」启用其一" if any_endpoint is not None
                      else "无可用对接实例——先到「对接配置」建标识（选定实例回填）")
            if migrate_err:
                detail = migrate_err  # 病根上浮（round-3 #2 先例）：迁移受阻 ≠ 没建过标识
            raise HTTPException(status_code=400, detail=detail)
    if not row.enabled:
        raise HTTPException(status_code=400, detail=f"端点已停用：{row.platform_id}")
    pack = _backfill_pack(db)
    if not pack["projects"] and not pack["topics"]:
        return {"ok": False, "endpoint": row.platform_id,
                "error": "平台暂无交付数据可回填——先做一次「数据同步」把本机数据拉进平台账本"}
    # 空判内容尺（评审 round-3 #1/#2）：日行须 message_ids 或摘要**有内容**才计数——
    # 行形判定放得过内容空壳（round-2 #3 同一损害面还剩入口：照发会覆盖本机有效暂存）；
    # 归因两形分开（#1 + round-4 #9 校准）：skipped>0 = 点名否决数（N 个日行被否决、剔除后
    # 无有内容可回填日行，混合形不虚报「全部」）；skipped==0 = 账本无可回填日行——不把
    # 操作员推向「撤销一个从未存在的否决」（R8 门理由点名被冒犯的输入）。本机接收面终门按
    # apply 可物化尺把关（#77 E2，round-12 #2），此侧内容尺是较宽的先门。
    def _bf_day_ok(t):
        return any(str(m).strip() for m in (t.get("message_ids") or [])) \
            or bool((t.get("timeline_summary") or "").strip())
    _n_days = (sum(1 for p in pack["projects"] for t in p["timelines"] if _bf_day_ok(t))
               + sum(1 for c in pack["topics"] for t in c["timelines"] if _bf_day_ok(t)))
    if _n_days == 0:
        if pack["skipped_rejected"] > 0:
            # 措辞不虚报「全部已被否决」（评审 round-4 #9：混合形 = N 日否决 + 余日内容全空，
            # 皆致零有内容日行）：点名否决数（满足 #1 让操作员知因）又不排除空内容日行
            _err74 = ("平台账本 %d 个日行被否决、剔除后无有内容可回填日行——拒绝下发"
                      "（防空壳包覆盖本机有效暂存）" % pack["skipped_rejected"])
        else:
            _err74 = ("平台账本无可回填日行（卡无日行或日行内容全空）——先做一次「数据同步」"
                      "把本机数据拉进平台账本再回填；拒绝下发防空壳包覆盖本机有效暂存")
        return {"ok": False, "endpoint": row.platform_id, "error": _err74}
    if payload.dry_run:
        # round-5 #2：预检 = 真实判定——上面两道拒发支对 dry_run 同样生效；此处已过门 →
        # 直接回包计数，不 POST、不碰本机暂存
        return {"ok": True, "endpoint": row.platform_id, "dry_run": True,
                "pack": {"projects": len(pack["projects"]), "topics": len(pack["topics"]),
                         "source_batch": pack["source_batch"], "batch_count": pack["batch_count"],
                         "skipped_rejected": pack["skipped_rejected"]}}
    url = "http://%s:%d/api/platform/backfill" % (row.system_host, row.system_port)
    body = {"platform_id": row.platform_id, "system_key": row.system_key, **pack}
    try:
        resp = _pd.httpx.post(url, json=body, timeout=60.0)
    except _pd.httpx.TimeoutException:
        return {"ok": False, "endpoint": row.platform_id, "error": "回填下发超时（%s，60s 无响应）" % url}
    except _pd.httpx.HTTPError as exc:
        return {"ok": False, "endpoint": row.platform_id,
                "error": "无法连接 %s：%s" % (url, exc.__class__.__name__)}
    except Exception as exc:  # noqa: BLE001 —— 契约闭合：异常回可读原因
        return {"ok": False, "endpoint": row.platform_id,
                "error": "回填下发异常：%s: %s" % (exc.__class__.__name__, exc)}
    try:
        rec = resp.json()
    except ValueError:
        return {"ok": False, "endpoint": row.platform_id,
                "error": "本机回填端点返回非 JSON（HTTP %d）" % resp.status_code}
    if resp.status_code != 200 or not isinstance(rec, dict):
        return {"ok": False, "endpoint": row.platform_id,
                "error": "本机回填端点 HTTP %d：%s" % (resp.status_code, str(rec)[:200])}
    # 业务门（#74，同 sync_send R8 口径）：本机拒收回执 200+accepted=False 对外呈失败，不绿灯
    if rec.get("accepted") is not True:
        return {"ok": False, "endpoint": row.platform_id, "receipt": rec,
                "error": "本机拒收（%s）：%s" % (rec.get("code") or "code 未回显",
                                          rec.get("reason") or "回填暂存未落盘")}
    return {"ok": True, "endpoint": row.platform_id,
            "pack": {"projects": len(pack["projects"]), "topics": len(pack["topics"]),
                     "source_batch": pack["source_batch"],
                     "batch_count": pack["batch_count"],
                     "skipped_rejected": pack["skipped_rejected"]},
            "receipt": rec}
