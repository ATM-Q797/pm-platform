"""项目过程数据汇聚 API（平台过程数据汇聚设计 §五/§六 · P2 导出 + P3 专题主数据批）。

- GET  /api/process-data/export/projects  项目清单.csv（协议 §三 9 列：项目行+阶段行 stage_no=phase_type）
- GET  /api/process-data/export/topics    专题清单.csv（协议 §三 7 列，topic_master 全行）
- GET  /api/process-data/topics/master    专题主数据列表（P3）
- POST /api/process-data/topics/master    专题录入（topic_code 重复 → 409，对齐 E2002 语义）

权限：全部 admin（用户 2026-12-11「相关功能权限仅admin」裁定）。
编码：全部 CSV = UTF-8 with BOM（协议 §三「Excel 直开」）；转义交 csv 模块（RFC 4180，
协议 §三 转义条款的平台侧兑现）。导出范围 = 全量含专项（is_special 不过滤——P1 批口径③）。
"""
from __future__ import annotations

import csv
import io
import json
import secrets
from datetime import date, datetime
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.deps import require_role
from app.database import get_db
from app.models import (
    AggregationDecision,
    DeliveryBatch,
    DeliveryProject,
    DeliveryProjectTimeline,
    DeliveryTopic,
    DeliveryTopicTimeline,
    Project,
    SyncEndpoint,
    TopicMaster,
    User,
)
from app.schemas.process_data import DecisionCreate, TopicMasterCreate, TopicMasterOut
from app.schemas.sync_endpoint import SyncSendRequest, SyncSendResult
from app.services.sync_endpoint_migration import ensure_migrated

router = APIRouter(prefix="/api/process-data", tags=["项目过程数据汇聚"])

_FP_READY: set = set()   # source_fingerprint 列已确认的 bind（_ensure_fp_column 幂等记忆）

# 协议 §三 包契约表头（列名与列序逐字一致——inbound.HEAD_CONTRACT 同源）
HEAD_PROJECTS = ["project_no", "category", "name", "owner", "market",
                 "plan_start", "plan_end", "platform_status", "stage_no"]
HEAD_TOPICS = ["topic_code", "显示名", "判据描述", "主题词", "排除词", "发件人", "是否启用"]
HEAD_DECISIONS = ["message_id", "item_type", "target", "decision", "decided_at", "decided_by", "备注"]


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


def _projects_csv_text(db: Session):
    """项目清单.csv 文本 + 数据行数（不含表头）。项目行 stage_no 置空、阶段行 stage_no=phase_type。"""
    buf = io.StringIO()
    w = csv.writer(buf)  # RFC 4180：QUOTE_MINIMAL 自动处理逗号/引号/换行
    w.writerow(HEAD_PROJECTS)
    n = 0
    projects = list(db.scalars(select(Project).order_by(Project.id)))
    for p in projects:
        # 项目行：主数据 8 列 + stage_no 空
        w.writerow([
            p.code, p.category or "", p.name, p.owner, p.market or "",
            p.plan_start.isoformat() if p.plan_start else "",
            p.plan_end.isoformat() if p.plan_end else "",
            p.status or "", "",
        ])
        n += 1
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
            n += 1
    return buf.getvalue(), n


def _topics_csv_text(db: Session):
    """专题清单.csv 文本 + 数据行数（不含表头）。多值「｜」分隔（本机拆分契约）。"""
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
    return buf.getvalue(), len(rows)


def _build_multipart(fields, files):
    """手工 multipart：文件名 UTF-8 原样进 Content-Disposition——收端 `_parse_multipart` 按裸 UTF-8
    解 filename，不走 httpx files=（非 ASCII 文件名的头部编码不受控会错位）。"""
    boundary = "----pmSync" + secrets.token_hex(8)
    out = b""
    for name, val in fields.items():
        out += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (boundary, name, val)).encode("utf-8")
    for name, (fn, data) in files.items():
        out += ("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\nContent-Type: text/csv\r\n\r\n" % (boundary, name, fn)).encode("utf-8")
        out += data + b"\r\n"
    out += ("--%s--\r\n" % boundary).encode("utf-8")
    return out, boundary


@router.get("/export/projects")
def export_projects_csv(
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """项目清单.csv（9 列）：项目行 stage_no 置空、阶段行 stage_no=phase_type（P1 批口径②既定）。

    全量含专项（is_special 不过滤——P1 批口径③）。阶段行 name 填阶段名、owner 填负责人串
    （契约未禁非空；包间差异对比把阶段名/负责人变化算变更，语义正确）。
    """
    text, _ = _projects_csv_text(db)
    return _csv_response(io.StringIO(text), "projects", "项目清单")


@router.get("/export/topics")
def export_topics_csv(
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """专题清单.csv（7 列）：topic_master 全行；多值字段「｜」分隔（本机 anchor_pool 拆分契约）。"""
    text, _ = _topics_csv_text(db)
    return _csv_response(io.StringIO(text), "topics", "专题清单")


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


@router.post("/sync-send", response_model=SyncSendResult)
def sync_send(
    payload: SyncSendRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """数据同步发包（P4-pre）：组 5 文件包 → multipart 发本机 /api/platform/sync → 一段回执。

    选定实例发包（用户口径②）：endpoint_id 缺省取首个启用端点（单实例免选）。
    dry_run=True 只组包回显清单（不发）——发前预检用。
    """
    migrate_err = ensure_migrated(db)  # 旧单行配置直连发包也先迁移（round-1 #3）
    if payload.endpoint_id is not None:
        row = db.get(SyncEndpoint, payload.endpoint_id)
        if row is None:
            raise HTTPException(status_code=404, detail=f"指定端点不存在：{payload.endpoint_id}")
    else:
        row = db.scalar(select(SyncEndpoint).where(SyncEndpoint.enabled.is_(True)).order_by(SyncEndpoint.id))
        if row is None:
            # 有端点但全停用 ≠ 没建过标识——文案分开报（round-6 #4）
            any_endpoint = db.scalar(select(SyncEndpoint.id).limit(1))
            detail = ("全部对接实例已停用——到「对接配置」启用其一" if any_endpoint is not None
                      else "无可用对接实例——先到「对接配置」建标识（选定实例发包）")
            if migrate_err:
                detail = migrate_err  # 病根上浮（round-3 #2）：迁移受阻 ≠ 没建过标识
            raise HTTPException(status_code=400, detail=detail)
    if not row.enabled:
        raise HTTPException(status_code=400, detail=f"端点已停用：{row.platform_id}")
    proj_text, n_proj = _projects_csv_text(db)
    top_text, n_top = _topics_csv_text(db)
    dec_text, n_dec, dec_ids = _decisions_csv_text(db)
    batch_id = datetime.now().strftime("%Y%m%d-%H%M%S-%f")  # 微秒段（round-1 #2）：同秒两发不撞收端幂等回放
    now_iso = datetime.now().isoformat(timespec="seconds")
    params = json.dumps({"mail_window": {"mode": "increment"}, "request_ts": now_iso}, ensure_ascii=False)
    meta = json.dumps({"batch_id": batch_id,
                       "row_counts": {"project": n_proj, "topic": n_top, "decision": n_dec},
                       "generated_at": now_iso}, ensure_ascii=False)
    files = {
        "项目清单.csv": ("项目清单.csv", ("\ufeff" + proj_text).encode("utf-8")),
        "专题清单.csv": ("专题清单.csv", ("\ufeff" + top_text).encode("utf-8")),
        "决策回推.csv": ("决策回推.csv", ("\ufeff" + dec_text).encode("utf-8")),
        "请求参数.json": ("请求参数.json", params.encode("utf-8")),
        "元数据.json": ("元数据.json", meta.encode("utf-8")),
    }
    if payload.dry_run:
        return SyncSendResult(ok=True, batch_id=batch_id, endpoint=row.platform_id, dry_run=True,
                              receipt={"row_counts": {"project": n_proj, "topic": n_top, "decision": n_dec},
                                       "bytes": sum(len(d) for _, (_, d) in files.items())})
    fields = {"platform_id": row.platform_id, "system_key": row.system_key}
    body, boundary = _build_multipart(fields, files)
    url = "http://%s:%d/api/platform/sync" % (row.system_host, row.system_port)
    try:
        resp = httpx.post(url, content=body,
                          headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary},
                          timeout=30.0)
    except httpx.TimeoutException:
        return SyncSendResult(ok=False, batch_id=batch_id, endpoint=row.platform_id,
                              error="发包超时（%s，30s 无响应）" % url)
    except httpx.HTTPError as exc:
        return SyncSendResult(ok=False, batch_id=batch_id, endpoint=row.platform_id,
                              error="无法连接 %s：%s" % (url, exc.__class__.__name__))
    except Exception as exc:  # noqa: BLE001 —— 契约闭合：任何异常回可读原因
        return SyncSendResult(ok=False, batch_id=batch_id, endpoint=row.platform_id,
                              error="发包异常：%s: %s" % (exc.__class__.__name__, exc))
    try:
        receipt = resp.json()
    except ValueError:
        return SyncSendResult(ok=False, batch_id=batch_id, endpoint=row.platform_id,
                              error="收包端返回非 JSON（HTTP %d）" % resp.status_code)
    if resp.status_code != 200 or not isinstance(receipt, dict):
        return SyncSendResult(ok=False, batch_id=batch_id, endpoint=row.platform_id,
                              error="收包端 HTTP %d：%s" % (resp.status_code, str(receipt)[:200]))
    # 业务拒收必须对外呈失败（round-1 #1，业务门 R8）：收端拒包回执是 200+accepted=False 形
    # （E1004 版本倒退 / E2001 表头漂移 / E2003 缺件…）——严格形「is not True」与收端惯例同尺
    # （mvp/run.py「if _r.get("accepted") is not True:」），缺 accepted 的回执也按失败呈（round-2 #2）
    if receipt.get("accepted") is not True:
        return SyncSendResult(ok=False, batch_id=batch_id, endpoint=row.platform_id, receipt=receipt,
                              error="收包端拒收（%s）：%s" % (receipt.get("code") or "code 未回显", receipt.get("reason") or "契约闸未过"))
    # 决策回推已随本包下发：账本 pending → pushed（pushed_batch_id=本批）——先落盘，避免下面落表
    # 失败 rollback 时一并回退掉下发留痕
    if dec_ids:
        for d in db.scalars(select(AggregationDecision).where(AggregationDecision.id.in_(dec_ids))):
            d.push_status = "pushed"
            d.pushed_batch_id = batch_id
        db.commit()
    # 增量门（用户 2026-12-16 ②「本地端无新增则不覆盖重拉」）：回执源指纹与最近落表指纹相同
    # → 不拉不覆盖，平台既有交付数据（含已提取摘要）不被本机降级重算污染；
    # 指纹随源输入变化（新邮件/挂接/决策执行），摘要重算不改指纹。
    fp = str(receipt.get("source_fingerprint") or "")
    latest = _latest_delivery_batch(db)
    if fp and latest is not None and (latest.source_fingerprint or "") == fp:
        return SyncSendResult(ok=True, batch_id=batch_id, endpoint=row.platform_id, receipt=receipt,
                              delivery={"skipped": "no_new_data",
                                        "reason": "本地无新增（源指纹未变）——不覆盖重拉，保留既有交付数据",
                                        "kept_batch_id": latest.batch_id})
    # S4 交付端点（P4 接入）：回执 accepted 后按 batch_id 拉 §9.8 两层 JSON 落 delivery_* 表。
    # 拉取/落表失败不改写 ok——一段回执已 accepted；失败以 delivery_error 呈现（可重拉）。
    delivery_summary = None
    delivery_error = None
    payload_d, err_d = _fetch_delivery(row, batch_id)
    if err_d:
        delivery_error = err_d
    else:
        try:
            delivery_summary = _store_delivery(db, batch_id, payload_d, source_fingerprint=fp)
        except Exception as exc:  # noqa: BLE001 —— 契约闭合：落表异常回可读原因，不掀翻 ok
            db.rollback()
            delivery_error = "交付数据落表失败：%s: %s" % (exc.__class__.__name__, exc)
    return SyncSendResult(ok=True, batch_id=batch_id, endpoint=row.platform_id, receipt=receipt,
                          delivery=delivery_summary, delivery_error=delivery_error)


def _fetch_delivery(row: SyncEndpoint, batch_id: str):
    """S4 交付端点拉取：GET /api/platform/delivery/{batch_id}?platform_id&system_key。

    返回 (payload|None, error|None)——所有异常折成可读原因，不裸抛。
    """
    url = "http://%s:%d/api/platform/delivery/%s" % (row.system_host, row.system_port, batch_id)
    params = {"platform_id": row.platform_id, "system_key": row.system_key}
    try:
        resp = httpx.get(url, params=params, timeout=30.0)
    except httpx.TimeoutException:
        return None, "交付数据拉取超时（%s，30s 无响应）" % url
    except httpx.HTTPError as exc:
        return None, "无法连接交付端点 %s：%s" % (url, exc.__class__.__name__)
    except Exception as exc:  # noqa: BLE001
        return None, "交付数据拉取异常：%s: %s" % (exc.__class__.__name__, exc)
    if resp.status_code != 200:
        return None, "交付端点 HTTP %d：%s" % (resp.status_code, str(getattr(resp, "text", ""))[:200])
    try:
        payload = resp.json()
    except ValueError:
        return None, "交付端点返回非 JSON（HTTP %d）" % resp.status_code
    if not isinstance(payload, dict) or payload.get("ok") is not True:
        return None, "交付端点响应异常：%s" % str(payload)[:200]
    return payload, None


def _msg_ids(v):
    """message_ids JSON 串 → list；取不出返回 []。"""
    try:
        out = json.loads(v or "[]")
        return [str(x) for x in out] if isinstance(out, list) else []
    except Exception:  # noqa: BLE001
        return []


def _store_delivery(db: Session, batch_id: str, payload: dict, source_fingerprint: str = "") -> dict:
    """交付 JSON 落 delivery_* 五表（同批重拉先清旧行——幂等）。

    source_fingerprint = 本地源指纹（增量门判据，见 sync_send）：payload 自带优先、回执兜底。
    """
    _ensure_fp_column(db)
    for model in (DeliveryProjectTimeline, DeliveryProject, DeliveryTopicTimeline, DeliveryTopic, DeliveryBatch):
        db.query(model).filter(model.batch_id == batch_id).delete()
    db.add(DeliveryBatch(batch_id=batch_id, delivered_at=str(payload.get("delivered_at") or ""),
                         source_fingerprint=str(payload.get("source_fingerprint") or source_fingerprint or "")))
    n_p = n_t = n_pt = n_tt = 0
    for p in payload.get("projects") or []:
        tls = p.get("timelines") or []
        mids = [str(x) for tl in tls for x in (tl.get("message_ids") or [])]
        db.add(DeliveryProject(
            batch_id=batch_id, project_no=str(p.get("project_no") or ""),
            project_name=str(p.get("project_name") or ""),
            platform_status=str(p.get("platform_status") or ""),
            current_stage=str(p.get("current_stage") or ""),
            latest_dynamic=str(p.get("latest_dynamic") or ""),
            email_count=int(p.get("email_count") or 0),
            message_ids=json.dumps(mids, ensure_ascii=False),
        ))
        n_p += 1
        for tl in tls:
            db.add(DeliveryProjectTimeline(
                batch_id=batch_id, project_no=str(p.get("project_no") or ""),
                timeline_day=str(tl.get("timeline_day") or ""),
                timeline_summary=str(tl.get("timeline_summary") or ""),
                key_owner=str(tl.get("key_owner") or ""),
                mail_subject=str(tl.get("mail_subject") or ""),
                message_ids=json.dumps([str(x) for x in (tl.get("message_ids") or [])], ensure_ascii=False),
            ))
            n_pt += 1
    for t in payload.get("topics") or []:
        tls = t.get("timelines") or []
        mids = [str(x) for tl in tls for x in (tl.get("message_ids") or [])]
        db.add(DeliveryTopic(
            batch_id=batch_id, topic_code=str(t.get("topic_code") or ""),
            topic_name=str(t.get("topic_name") or ""),
            latest_dynamic=str(t.get("latest_dynamic") or ""),
            email_count=int(t.get("email_count") or 0),
            confirm_status=str(t.get("confirm_status") or "final"),
            message_ids=json.dumps(mids, ensure_ascii=False),
        ))
        n_t += 1
        for tl in tls:
            db.add(DeliveryTopicTimeline(
                batch_id=batch_id, topic_code=str(t.get("topic_code") or ""),
                timeline_day=str(tl.get("timeline_day") or ""),
                timeline_summary=str(tl.get("timeline_summary") or ""),
                mail_subject=str(tl.get("mail_subject") or ""),
                key_owner=str(tl.get("key_owner") or ""),
                confirm_status=str(t.get("confirm_status") or "final"),
                message_ids=json.dumps([str(x) for x in (tl.get("message_ids") or [])], ensure_ascii=False),
            ))
            n_tt += 1
    db.flush()
    _backfill_decisions(db, batch_id)  # 跨批合并规则：新批按账本回填决策态（设计 §2.3）
    db.commit()
    return {"projects": n_p, "project_timelines": n_pt, "topics": n_t, "topic_timelines": n_tt}


def _decisions_csv_text(db: Session):
    """决策回推.csv 文本 + 数据行数 + 账本 id 列表（pending 账本按 message_id 展开）。

    协议 §三 7 列：message_id / item_type / target / decision / decided_at / decided_by / 备注。
    item_type：target_type=project → project_link；topic → topic。decision：confirm→adopt，reject→reject。
    """
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(HEAD_DECISIONS)
    rows = list(db.scalars(select(AggregationDecision)
                           .where(AggregationDecision.push_status == "pending")
                           .order_by(AggregationDecision.id)))
    n = 0
    for d in rows:
        item_type = "topic" if d.target_type == "topic" else "project_link"
        verdict = "adopt" if d.decision == "confirm" else "reject"
        note = "平台确认" if d.decision == "confirm" else "平台驳回"
        decided_at = d.decided_at.isoformat() if d.decided_at else ""
        for mid in _msg_ids(d.message_ids):
            w.writerow([mid, item_type, d.target_code, verdict, decided_at, d.decided_by or "", note])
            n += 1
    return buf.getvalue(), n, [d.id for d in rows]


def _backfill_decisions(db: Session, batch_id: str) -> None:
    """新批落表后按账本回填（设计 §2.3 跨批合并规则）。

    已确认日 → 直接带决策态落表（不回汇聚页待审，进决策库）；
    已否决日：project 侧本地生效（清除展示）；topic 侧若同日出现全新 message_ids → 视作新待审日（不回填否决）。
    """
    decs = {(d.target_type, d.target_code, d.timeline_day): d
            for d in db.scalars(select(AggregationDecision))}
    if not decs:
        return
    for t in db.scalars(select(DeliveryProjectTimeline).where(DeliveryProjectTimeline.batch_id == batch_id)):
        d = decs.get(("project", t.project_no, t.timeline_day))
        if d is not None:
            t.decision = d.decision
            t.decided_at = d.decided_at
            t.decided_by = d.decided_by
    for t in db.scalars(select(DeliveryTopicTimeline).where(DeliveryTopicTimeline.batch_id == batch_id)):
        d = decs.get(("topic", t.topic_code, t.timeline_day))
        if d is None:
            continue
        if d.decision == "reject":
            old = set(_msg_ids(d.message_ids))
            new = set(_msg_ids(t.message_ids))
            if new - old:  # 同日出现全新邮件 → 新待审日，不回填否决
                continue
        t.decision = d.decision
        t.decided_at = d.decided_at
        t.decided_by = d.decided_by


def _latest_delivery_batch(db: Session):
    _ensure_fp_column(db)
    return db.scalars(select(DeliveryBatch).order_by(DeliveryBatch.id.desc())).first()


def _ensure_fp_column(db: Session) -> None:
    """source_fingerprint 列存在性（存量库 ALTER 兜底；测试库 create_all 自带列）。
    幂等：按 bind 记忆已确认过的连接目标。"""
    bind = db.get_bind()
    key = id(bind)
    if key in _FP_READY:
        return
    from sqlalchemy import inspect, text
    cols = [c["name"] for c in inspect(bind).get_columns("delivery_batches")]
    if "source_fingerprint" not in cols:
        db.execute(text("ALTER TABLE delivery_batches ADD COLUMN source_fingerprint VARCHAR(64) NOT NULL DEFAULT ''"))
        db.commit()
    _FP_READY.add(key)


def _reject_targets(db: Session) -> set:
    """账本里有 reject 记录的 (target_type, target_code) 集——被否决日的行随下批消失后，
    卡是否含被拒内容仍须由此判定（否决出清 2026-12-16 ③ 的账本感知面）。"""
    return {(d.target_type, d.target_code) for d in db.scalars(
        select(AggregationDecision).where(AggregationDecision.decision == "reject"))}


def _clean_reject_display(rows: list, latest_dynamic: str, has_reject: bool = False):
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


def _project_timeline_out(t: DeliveryProjectTimeline) -> dict:
    return {
        "timeline_day": t.timeline_day, "timeline_summary": t.timeline_summary,
        "key_owner": t.key_owner, "mail_subject": t.mail_subject,
        "message_ids": _msg_ids(t.message_ids),
        "decision": t.decision,
        "decided_at": t.decided_at.isoformat() if t.decided_at else None,
        "decided_by": t.decided_by,
    }


def _topic_timeline_out(t: DeliveryTopicTimeline) -> dict:
    return {
        "timeline_day": t.timeline_day, "timeline_summary": t.timeline_summary,
        "mail_subject": t.mail_subject, "key_owner": t.key_owner,
        "confirm_status": t.confirm_status,
        "message_ids": _msg_ids(t.message_ids),
        "decision": t.decision,
        "decided_at": t.decided_at.isoformat() if t.decided_at else None,
        "decided_by": t.decided_by,
    }


@router.get("/projects")
def list_project_cards(
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """待审项目卡数据（P4 点亮）：最新交付批次的 delivery_projects + timelines。"""
    batch = _latest_delivery_batch(db)
    if batch is None:
        return {"batch_id": "", "delivered_at": "", "projects": []}
    rows = list(db.scalars(select(DeliveryProject).where(DeliveryProject.batch_id == batch.batch_id)
                           .order_by(DeliveryProject.id)))
    tls = list(db.scalars(select(DeliveryProjectTimeline)
                          .where(DeliveryProjectTimeline.batch_id == batch.batch_id)
                          .order_by(DeliveryProjectTimeline.id)))
    by_no: dict = {}
    for t in tls:
        by_no.setdefault(t.project_no, []).append(_project_timeline_out(t))
    rej_targets = _reject_targets(db)   # 否决出清账本感知（2026-12-16 ③）
    codes = [r.project_no for r in rows]
    pmap = {p.code: p for p in db.scalars(select(Project).where(Project.code.in_(codes)))} if codes else {}
    out = []
    for r in rows:
        tls_out = by_no.get(r.project_no, [])
        # 全部可审日决策完 → 卡整体从汇聚页消失（设计 §2.2 交互；项目行可审日=全部日）。
        # 零时间线卡保留展示（按 P4 形态显示「暂无时间线」）——消失条件只覆盖「有可审日且全已决策」。
        if tls_out and not any(t["decision"] is None for t in tls_out):
            continue
        p = pmap.get(r.project_no)
        tls_out, dyn = _clean_reject_display(tls_out, r.latest_dynamic,
                                            has_reject=("project", r.project_no) in rej_targets)  # 否决出清（2026-12-16 ③）
        out.append({
            "project_no": r.project_no, "project_name": r.project_name,
            "platform_status": r.platform_status, "current_stage": r.current_stage,
            "latest_dynamic": dyn, "email_count": r.email_count,
            "plan_start": p.plan_start.isoformat() if p and p.plan_start else None,
            "plan_end": p.plan_end.isoformat() if p and p.plan_end else None,
            "timelines": tls_out,
        })
    return {"batch_id": batch.batch_id, "delivered_at": batch.delivered_at, "projects": out}


@router.get("/topics")
def list_topic_cards(
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """待审专题卡数据（P4 点亮）：最新交付批次的 delivery_topics + timelines。"""
    batch = _latest_delivery_batch(db)
    if batch is None:
        return {"batch_id": "", "delivered_at": "", "topics": []}
    rows = list(db.scalars(select(DeliveryTopic).where(DeliveryTopic.batch_id == batch.batch_id)
                           .order_by(DeliveryTopic.id)))
    tls = list(db.scalars(select(DeliveryTopicTimeline)
                          .where(DeliveryTopicTimeline.batch_id == batch.batch_id)
                          .order_by(DeliveryTopicTimeline.id)))
    by_code: dict = {}
    for t in tls:
        by_code.setdefault(t.topic_code, []).append(_topic_timeline_out(t))
    rej_targets = _reject_targets(db)   # 否决出清账本感知（2026-12-16 ③）
    out = []
    for r in rows:
        tls_out = by_code.get(r.topic_code, [])
        # 可审日 = confirm_status=auto 的日（交付面 confirm_status 为专题级——协议 §十 timelines[] 无日级字段）；
        # 无待审日即退场（用户 2026-12-16 ③裁定「审核中内容是我已经确认过的，按规则不应该显示在这」）：
        # 零可审日的终态卡与「全部可审日已决策」同口径消失（设计 §2.2 交互）——确认日已在决策库展示。
        reviewable = [t for t in tls_out if t.get("confirm_status") == "auto"]
        if not any(t["decision"] is None for t in reviewable):
            continue
        tls_out, dyn = _clean_reject_display(tls_out, r.latest_dynamic,
                                            has_reject=("topic", r.topic_code) in rej_targets)  # 否决出清（2026-12-16 ③）
        out.append({
            "topic_code": r.topic_code, "topic_name": r.topic_name,
            "latest_dynamic": dyn, "email_count": r.email_count,
            "confirm_status": r.confirm_status,
            "timelines": tls_out,
        })
    return {"batch_id": batch.batch_id, "delivered_at": batch.delivered_at, "topics": out}


@router.post("/decisions")
def create_decision(
    payload: DecisionCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """日级确认/否决（设计 §2.3 · P5）：写 aggregation_decisions 账本 + 回填 delivery timeline 三列。

    专题行限 confirm_status=auto 的日（终态不可再裁）；项目行全部日可裁。
    已决策日再裁 → 409（决策库本期只读，无编辑/撤销）。
    """
    batch = _latest_delivery_batch(db)
    if batch is None:
        raise HTTPException(status_code=400, detail="暂无交付数据——先做一次「数据同步」")
    if payload.target_type == "project":
        tl = db.scalar(select(DeliveryProjectTimeline).where(
            DeliveryProjectTimeline.batch_id == batch.batch_id,
            DeliveryProjectTimeline.project_no == payload.target_code,
            DeliveryProjectTimeline.timeline_day == payload.timeline_day))
    else:
        tl = db.scalar(select(DeliveryTopicTimeline).where(
            DeliveryTopicTimeline.batch_id == batch.batch_id,
            DeliveryTopicTimeline.topic_code == payload.target_code,
            DeliveryTopicTimeline.timeline_day == payload.timeline_day))
    if tl is None:
        raise HTTPException(status_code=404, detail=f"该日数据不存在：{payload.target_code} {payload.timeline_day}")
    if payload.target_type == "topic" and (tl.confirm_status or "") != "auto":
        raise HTTPException(status_code=400,
                            detail=f"该日不可裁（confirm_status={tl.confirm_status or '空'}）——专题行仅 auto 日可裁")
    if tl.decision is not None:
        raise HTTPException(status_code=409, detail=f"该日已决策（{tl.decision}）——决策库只读，不可改判")
    if not _msg_ids(tl.message_ids):
        raise HTTPException(status_code=400, detail="该日无 message_id 可回推——不可裁（回推须有邮件 message_id）")
    who = user.name or user.username
    now = datetime.now()
    row = db.scalar(select(AggregationDecision).where(
        AggregationDecision.target_type == payload.target_type,
        AggregationDecision.target_code == payload.target_code,
        AggregationDecision.timeline_day == payload.timeline_day))
    if row is None:
        row = AggregationDecision(target_type=payload.target_type, target_code=payload.target_code,
                                  timeline_day=payload.timeline_day)
        db.add(row)
    # upsert（同日全新邮件的 topic 再审场景）：账本重置 pending，回推新 message_ids
    row.decision = payload.decision
    row.message_ids = tl.message_ids or "[]"
    row.push_status = "pending"
    row.pushed_batch_id = None
    row.decided_by = who
    row.decided_at = now
    tl.decision = payload.decision
    tl.decided_at = now
    tl.decided_by = who
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="该日已决策（并发）——决策库只读，不可改判") from exc
    return {"ok": True, "target_type": payload.target_type, "target_code": payload.target_code,
            "timeline_day": payload.timeline_day, "decision": payload.decision,
            "decided_at": now.isoformat(timespec="seconds"), "decided_by": who}


@router.get("/archive")
def list_archive(
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """决策库数据（设计 §四 · P5）：只含已确认日的项目卡与专题卡（只读）。"""
    batch = _latest_delivery_batch(db)
    if batch is None:
        return {"batch_id": "", "projects": [], "topics": []}
    proj_rows = list(db.scalars(select(DeliveryProject).where(DeliveryProject.batch_id == batch.batch_id)
                                .order_by(DeliveryProject.id)))
    proj_tls = list(db.scalars(select(DeliveryProjectTimeline)
                               .where(DeliveryProjectTimeline.batch_id == batch.batch_id,
                                      DeliveryProjectTimeline.decision == "confirm")
                               .order_by(DeliveryProjectTimeline.id)))
    by_no: dict = {}
    for t in proj_tls:
        by_no.setdefault(t.project_no, []).append(_project_timeline_out(t))
    rej_targets = _reject_targets(db)   # 否决出清账本感知（2026-12-16 ③）：决策库卡最新动态同口径重建
    codes = [r.project_no for r in proj_rows if r.project_no in by_no]
    pmap = {p.code: p for p in db.scalars(select(Project).where(Project.code.in_(codes)))} if codes else {}
    projects = []
    for r in proj_rows:
        days = by_no.get(r.project_no)
        if not days:
            continue
        p = pmap.get(r.project_no)
        latest = max(days, key=lambda x: x.get("decided_at") or "")
        _rows, dyn = _clean_reject_display(days, r.latest_dynamic,
                                          has_reject=("project", r.project_no) in rej_targets)
        projects.append({
            "project_no": r.project_no, "project_name": r.project_name,
            "platform_status": r.platform_status, "current_stage": r.current_stage,
            "latest_dynamic": dyn, "email_count": r.email_count,
            "plan_start": p.plan_start.isoformat() if p and p.plan_start else None,
            "plan_end": p.plan_end.isoformat() if p and p.plan_end else None,
            "confirmed_by": latest.get("decided_by"), "confirmed_at": latest.get("decided_at"),
            "timelines": _rows,
        })
    topic_rows = list(db.scalars(select(DeliveryTopic).where(DeliveryTopic.batch_id == batch.batch_id)
                                 .order_by(DeliveryTopic.id)))
    topic_tls = list(db.scalars(select(DeliveryTopicTimeline)
                                .where(DeliveryTopicTimeline.batch_id == batch.batch_id,
                                       DeliveryTopicTimeline.decision == "confirm")
                                .order_by(DeliveryTopicTimeline.id)))
    # 全行索引（批 #71，用户两问②）：local_confirmed 卡无 confirm 日，时间线从这里取
    topic_tls_all: dict = {}
    for t in db.scalars(select(DeliveryTopicTimeline)
                        .where(DeliveryTopicTimeline.batch_id == batch.batch_id)
                        .order_by(DeliveryTopicTimeline.id)):
        topic_tls_all.setdefault(t.topic_code, []).append(t)
    by_code: dict = {}
    for t in topic_tls:
        by_code.setdefault(t.topic_code, []).append(_topic_timeline_out(t))
    topics = []
    for r in topic_rows:
        days = by_code.get(r.topic_code)
        # 本机确认卡（批 #71，用户两问②）：local_confirmed 终态不经平台决策、无 confirm 日，
        # 但属「已确认数据」（设计 §四决策库定位）——入决策库展示（角标「系统端已人工审核通过」）；
        # 此前 #69 口径界定为两侧均不显示，专题信息在平台无任何可见面。
        local_card = (r.confirm_status == "local_confirmed") and not days
        if not days and not local_card:
            continue
        if local_card:
            days = [_topic_timeline_out(t) for t in topic_tls_all.get(r.topic_code, [])]
            confirmed_by = confirmed_at = None
        else:
            latest = max(days, key=lambda x: x.get("decided_at") or "")
            confirmed_by, confirmed_at = latest.get("decided_by"), latest.get("decided_at")
        _rows, dyn = _clean_reject_display(days, r.latest_dynamic,
                                          has_reject=("topic", r.topic_code) in rej_targets)
        topics.append({
            "topic_code": r.topic_code, "topic_name": r.topic_name,
            "latest_dynamic": dyn, "email_count": r.email_count,
            "confirm_status": r.confirm_status,
            "confirmed_by": confirmed_by, "confirmed_at": confirmed_at,
            "timelines": _rows,
        })
    return {"batch_id": batch.batch_id, "projects": projects, "topics": topics}


@router.get("/export/decisions")
def export_decisions_csv(
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """决策回推.csv（协议 §三 7 列）——发包同源，留调试/预览口（设计 §六）。"""
    text, _n, _ids = _decisions_csv_text(db)
    return _csv_response(io.StringIO(text), "decisions", "决策回推")
