"""项目过程数据汇聚 API（平台过程数据汇聚设计 §五/§六 · P2 导出 + P3 专题主数据批）。

- GET  /api/process-data/export/projects  项目清单.csv（协议 §三 9 列：项目行+阶段行 stage_no=phase_type）
- GET  /api/process-data/export/topics    专题清单.csv（协议 §三 7 列，topic_master 全行）
- GET  /api/process-data/topics/master    专题主数据列表（P3）
- POST /api/process-data/topics/master    专题录入（topic_code 重复 → 409，对齐 E2002 语义）
- POST /api/process-data/topics/master/import  专题清单批量导入（批 专题清单导入导出-2026-12-20：重复码跳过、坏文件整体拒绝）
- 卡行集组装单源 = app/services/project_dynamics.py（批 决策库数据入项目视图-2026-12-18 T1）——
  archive/projects/topics 三端点薄壳调用，响应逐字段零变化（既有 pytest 面钉）。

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
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.deps import require_role
from app.database import get_db
from app.models import (
    AggregationDecision,
    DeliveryBatch,
    DeliveryProject,
    DeliveryProjectTimeline,
    DeliveryRemoval,
    DeliveryTopic,
    DeliveryTopicTimeline,
    Project,
    SyncEndpoint,
    SyncJob,
    TopicMaster,
    User,
)
from app.schemas.process_data import (
    DecisionCreate, TopicImportResult, TopicImportRowFail, TopicImportRowSkip,
    TopicMasterCreate, TopicMasterOut,
)
from app.schemas.sync_endpoint import SyncSendAccepted, SyncSendRequest
from app.services import delivery_current
from app.services.project_dynamics import (
    archived_project_cards,
    archived_topic_cards,
    card_name_status as _card_name_status,
    pending_project_cards,
    pending_topic_cards,
)
from app.services.sync_endpoint_migration import ensure_migrated
from app.routers import process_data_sync_jobs as _sj   # 作业域（受理分类/轮询代理/finalize，晚绑定共享面）

router = APIRouter(prefix="/api/process-data", tags=["项目过程数据汇聚"])

_FP_READY: set = set()   # source_fingerprint 列已确认的 bind（_ensure_fp_column 幂等记忆）

# 受理预算（批 #87，AC8 窗口回落：旧 SYNC_COMPUTE_TIMEOUT 600s 是围绕串行运算链抬出来的——
# 受理拆分后本机在受理内不再运算（运算离链 webapp._JOBS 后台作业），本窗只覆盖「组包+入档+
# 落账+建作业」秒级工作 ×10 余量；校验链 = 前端 95s > nginx 全局 90s > 本窗 60s（设计档 §4 表））
SYNC_COMPUTE_TIMEOUT = 60.0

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


@router.post("/topics/master/import", response_model=TopicImportResult)
async def import_topics_master(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """专题清单批量导入（批 专题清单导入导出 · 设计档 §2）：7 列 CSV 逐行走既有校验域。

    冲突策略唯一 = 重复码跳过（R3——端点不收策略参数，弹窗明示）；坏文件（空/表头不符/
    非 UTF-8/非法 CSV）整体拒绝 400 零半批（R4）；行级失败只败该行（物理行号+原因上浮），
    合法行单次 commit（R5）；仅 admin（R6）。row = CSV 物理行号（csv.reader line_num，
    表头为第 1 行——引号内含换行的单元格行号仍指用户看到的物理行）。
    """
    raw = await file.read()
    try:
        text = raw.decode("utf-8-sig")  # 剥 BOM——平台导出文件带 BOM，回导必须剥（设计档 §2.2 步1）
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="文件不是 UTF-8 编码")
    if not text.strip():
        raise HTTPException(status_code=400, detail="文件为空")
    reader = csv.reader(io.StringIO(text))  # RFC 4180 转义还原——与导出 csv.writer 同尺反向（步2）
    try:
        header = next(reader, None)
        records = [(rec, reader.line_num) for rec in reader]
    except csv.Error:
        raise HTTPException(status_code=400, detail="文件不是合法 CSV")
    if header is None:
        raise HTTPException(status_code=400, detail="文件为空")
    actual = [c.strip() for c in header]  # 表头去空白后逐列全等——列名与列序都要等（步3，R4）
    if actual != HEAD_TOPICS:
        raise HTTPException(
            status_code=400,
            detail=f"表头不符：期望「{','.join(HEAD_TOPICS)}」，实际「{','.join(actual)}」")
    db_codes = set(db.scalars(select(TopicMaster.topic_code)))
    skipped_rows: list[TopicImportRowSkip] = []
    failed_rows: list[TopicImportRowFail] = []
    pending: list[TopicMasterCreate] = []
    seen: set[str] = set()  # 文件内互重只记合法待写行（见下行注释）
    total = 0  # 数据行数 = 非空行数——三分项和恒 = total（尾空行不计）
    for rec, lineno in records:
        if not rec:
            continue  # 空行（文件尾手留空行等）不是数据行——跳过，不计 total、不报「0 列」费解失败
        total += 1
        if len(rec) != 7:
            failed_rows.append(TopicImportRowFail(row=lineno, reason=f"列数不足/超出（{len(rec)} 列）"))
            continue
        enabled_cell = rec[6].strip()
        if enabled_cell not in ("是", "否"):  # 严格枚举——空值/异值行失败，不默认（业务门）
            failed_rows.append(TopicImportRowFail(row=lineno, reason="是否启用必须为「是」或「否」"))
            continue
        try:
            payload = TopicMasterCreate(
                topic_code=rec[0], display_name=rec[1], criteria_desc=rec[2],
                keywords=rec[3], exclude_words=rec[4], senders=rec[5],
                enabled=(enabled_cell == "是"),
            )
        except ValidationError as exc:
            err0 = exc.errors()[0]
            ctx_err = (err0.get("ctx") or {}).get("error")
            reason = str(ctx_err) if ctx_err is not None else str(err0.get("msg") or exc)
            failed_rows.append(TopicImportRowFail(row=lineno, reason=reason))  # validator 原文上浮
            continue
        # 查重预筛（步5，R3）：文件内互重只对「合法待写行」计——首现行校验失败的码不落库，
        # 次现合法行照常建（对库中不存在的码谎报「跳过」才是不诚实）。
        if payload.topic_code in seen or payload.topic_code in db_codes:
            skipped_rows.append(TopicImportRowSkip(row=lineno, code=payload.topic_code))
            continue
        seen.add(payload.topic_code)
        pending.append(payload)
    for payload in pending:  # 幂等写入（步6，R5）：合法行集单次 commit
        db.add(TopicMaster(
            topic_code=payload.topic_code,
            display_name=payload.display_name.strip(),
            criteria_desc=payload.criteria_desc.strip(),
            keywords=payload.keywords.strip(),
            exclude_words=payload.exclude_words.strip(),
            senders=payload.senders.strip(),
            enabled=payload.enabled,
            created_by=user.id,
        ))
    try:
        db.commit()
    except IntegrityError as exc:  # 查重与插入非原子的并发窗口兜底（同 create_topic_master 手法）
        db.rollback()
        raise HTTPException(status_code=400, detail="导入瞬间出现并发写入，请重试") from exc
    return TopicImportResult(
        total=total, created=len(pending), skipped=len(skipped_rows), failed=len(failed_rows),
        skipped_rows=skipped_rows, failed_rows=failed_rows,
    )


@router.post("/sync-send", response_model=SyncSendAccepted)
def sync_send(
    payload: SyncSendRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """数据同步发包·受理段（批 #87 T3/T4 · 设计档 §3.2）：组 5 文件包 → multipart 发本机
    受理端点（timeout=60.0 受理预算）→ 受理回执分类落 sync_jobs 账本 → 秒级返回受理契约。
    链上不再有覆盖运算时长的等待窗（AC8）：运算在本机后台作业执行，平台轮询驱动收尾
    （轮询代理/受理分类/finalize 本体在 process_data_sync_jobs.py——长度处置第二刀外移）。

    **失败即终态**（§3.2）：受理超时/HTTP 非 200/非 JSON/accepted=False/连接失败 → sync_job
    即 failed + 现行文案库——这些形态无后台可等，终态是唯一诚实呈现。
    dry_run=True 只组包回显清单（不发）——发前预检用（契约不变）。"""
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
    # compute=increment（批 #73 T1 契约保留，批 #87 起运算在本机后台作业执行）：本机受理后
    # 建作业跑增量重算，平台轮询 job-status 至 done 才拉交付——同步得到的数据永远出自本次清单。
    params = json.dumps({"mail_window": {"mode": "increment"}, "request_ts": now_iso,
                         "compute": "increment"}, ensure_ascii=False)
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
        return SyncSendAccepted(ok=True, batch_id=batch_id, endpoint=row.platform_id, status="dry_run",
                                dry_run=True,
                                receipt={"row_counts": {"project": n_proj, "topic": n_top, "decision": n_dec},
                                         "bytes": sum(len(d) for _, (_, d) in files.items())})
    _sj.cleanup_expired_jobs(db)   # 决策 6：新同步时机会性清理 7 天前终态行（无调度器）
    job_row = SyncJob(batch_id=batch_id, endpoint_id=row.id, platform_id=row.platform_id, status="sending")
    db.add(job_row)
    db.commit()   # 先落账再发包：发包中断（进程崩/网络断）也有 sending 行可观测、可龄限终态
    fields = {"platform_id": row.platform_id, "system_key": row.system_key}
    body, boundary = _build_multipart(fields, files)
    url = "http://%s:%d/api/platform/sync" % (row.system_host, row.system_port)
    try:
        resp = httpx.post(url, content=body,
                          headers={"Content-Type": "multipart/form-data; boundary=%s" % boundary},
                          timeout=SYNC_COMPUTE_TIMEOUT)
    except httpx.TimeoutException:
        return _sj.fail_now(db, job_row, "发包超时（%s，%ds 无响应——本机受理未在窗内回执，请重发一次「数据同步」（增量幂等，安全））"
                                        % (url, int(SYNC_COMPUTE_TIMEOUT)))
    except httpx.HTTPError as exc:
        return _sj.fail_now(db, job_row, "无法连接 %s：%s" % (url, exc.__class__.__name__))
    except Exception as exc:  # noqa: BLE001 —— 契约闭合：任何异常回可读原因
        return _sj.fail_now(db, job_row, "发包异常：%s: %s" % (exc.__class__.__name__, exc))
    try:
        receipt = resp.json()
    except ValueError:
        return _sj.fail_now(db, job_row, "收包端返回非 JSON（HTTP %d）" % resp.status_code)
    if resp.status_code != 200 or not isinstance(receipt, dict):
        return _sj.fail_now(db, job_row, "收包端 HTTP %d：%s" % (resp.status_code, str(receipt)[:200]))
    # 业务拒收必须对外呈失败（round-1 #1，业务门 R8）：严格形「is not True」与收端惯例同尺。
    # 受理失败（E1001 身份/E2001 表头/E2003 缺件/E1004 版本倒退…）无后台可等 → failed 终态。
    if receipt.get("accepted") is not True:
        return _sj.fail_now(db, job_row,
                            "收包端拒收（%s）：%s" % (receipt.get("code") or "code 未回显",
                                                     receipt.get("reason") or "契约闸未过"),
                            receipt=receipt)
    # 决策回推已随本包下发：账本 pending → pushed（pushed_batch_id=本批）——先落盘，避免下面
    # 落账失败 rollback 时一并回退掉下发留痕（现行语义平移）。
    if dec_ids:
        for d in db.scalars(select(AggregationDecision).where(AggregationDecision.id.in_(dec_ids))):
            d.push_status = "pushed"
            d.pushed_batch_id = batch_id
        db.commit()
    # 受理回执分类落账（§2.4 矩阵）：新包 accepted → 轮询；幂等回放 → done+skipped；
    # 旧机快响 → 内联收尾；60s 掐断形 → done + skipped 可读降级。
    _sj.accept_local_receipt(db, job_row, receipt)
    out_row = db.scalar(select(SyncJob).where(SyncJob.batch_id == batch_id))
    if out_row.status in ("done", "failed", "pulling"):
        return _sj.sync_send_terminal(out_row)
    return SyncSendAccepted(ok=True, batch_id=batch_id, endpoint=row.platform_id,
                            status="accepted", receipt=receipt)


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
    # removed 落账（批 #72 §5.2 / 协议档 §十）：退出事实进 delivery_removals（append-only）——
    # 同批同项不重复入账（幂等）；历史批次行零删除（批次账本语义保留），视图排除在合并层做
    for rm in payload.get("removed") or []:
        code = str(rm.get("code") or "")
        if not code:
            continue
        entity = str(rm.get("entity") or "project")
        exists = db.scalar(select(DeliveryRemoval).where(
            DeliveryRemoval.entity == entity, DeliveryRemoval.code == code))
        if exists is None:
            db.add(DeliveryRemoval(batch_id=batch_id, entity=entity, code=code,
                                   removed_at=str(rm.get("removed_at") or "")))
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
    # 决策态不回填（批 #72 E5：_backfill_decisions 批内回填退役）——timeline decision 三列
    # 保留列位不写入；权威源 = aggregation_decisions 账本，读数由合并层覆盖
    # （app.services.delivery_current，§5.2）。
    db.commit()
    summary = {"projects": n_p, "project_timelines": n_pt, "topics": n_t, "topic_timelines": n_tt}
    # 主数据缺名项目号（批 #73 T5）：本机响亮留痕 + 随落表摘要上浮，平台状态条呈现（不静默）
    _gaps = [str(x) for x in (payload.get("name_gaps") or []) if str(x).strip()]
    if _gaps:
        summary["name_gaps"] = _gaps
    return summary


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


@router.get("/projects")
def list_project_cards(
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """待审项目卡数据（P4 点亮）：跨批合并层——页面不再只读最新批，历史数据持续可见；
    薄壳 = pending_project_cards（组装单源 project_dynamics.py，T1 迁出，响应逐字段零变化——pytest 面钉）。"""
    latest_batch = _latest_delivery_batch(db)
    return {"batch_id": latest_batch.batch_id if latest_batch else "",
            "delivered_at": latest_batch.delivered_at if latest_batch else "",
            "projects": pending_project_cards(db)}


@router.get("/topics")
def list_topic_cards(
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """待审专题卡数据（P4 点亮）：跨批合并层——同构（专题码 /（码, 日）），页面不再只读最新批；
    薄壳 = pending_topic_cards（组装单源，T1 迁出，响应逐字段零变化）。"""
    latest_batch = _latest_delivery_batch(db)
    return {"batch_id": latest_batch.batch_id if latest_batch else "",
            "delivered_at": latest_batch.delivered_at if latest_batch else "",
            "topics": pending_topic_cards(db)}


@router.post("/decisions")
def create_decision(
    payload: DecisionCreate,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """日级确认/否决（设计 §2.3 · P5；批 #72 E4 合并层改造）：写 aggregation_decisions 账本；
    定位按合并行集（增量包下目标日行驻留早批即 404 的旧形态已废）；409 门改读账本现行决策
    （timeline decision 三列保留列位不写入——列位恒空，门若仍读列位则幂等失效）。

    专题行限 confirm_status=auto 的日（终态不可再裁）；项目行全部日可裁。
    已决策日再裁 → 409（决策库本期只读，无编辑/撤销）。
    """
    latest_batch = _latest_delivery_batch(db)
    if latest_batch is None:
        raise HTTPException(status_code=400, detail="暂无交付数据——先做一次「数据同步」")
    if payload.target_type == "project" and payload.target_code in delivery_current.removed_codes(db):
        raise HTTPException(status_code=404, detail=f"该项目已退出交付：{payload.target_code}（退出事实持久，不可裁）")
    if payload.target_type == "project":
        day = delivery_current.find_merged_project_day(db, payload.target_code, payload.timeline_day)
    else:
        day = delivery_current.find_merged_topic_day(db, payload.target_code, payload.timeline_day)
    if day is None:
        raise HTTPException(status_code=404, detail=f"该日数据不存在：{payload.target_code} {payload.timeline_day}")
    if payload.target_type == "topic" and (day.get("confirm_status") or "") != "auto":
        raise HTTPException(status_code=400,
                            detail=f"该日不可裁（confirm_status={day.get('confirm_status') or '空'}）——专题行仅 auto 日可裁")
    if not (day.get("message_ids") or []):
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
    elif row.decision is not None and row.decision != payload.decision:
        # 重裁例外（现行账本语义平移）：topic reject 行同日出现全新 message_ids = 新待审日，
        # 允许重裁（upsert 重置 pending）；其余改判 → 409（决策库只读）
        _rejudge = (payload.target_type == "topic" and row.decision == "reject"
                    and (set(day.get("message_ids") or []) - set(_msg_ids(row.message_ids))))
        if not _rejudge:
            raise HTTPException(status_code=409,
                                detail=f"该日已决策（{row.decision}）——决策库只读，不可改判")
    # upsert（同日全新邮件的 topic 再审场景）：账本重置 pending，回推新 message_ids
    row.decision = payload.decision
    row.message_ids = json.dumps(day.get("message_ids") or [], ensure_ascii=False)
    row.push_status = "pending"
    row.pushed_batch_id = None
    row.decided_by = who
    row.decided_at = now
    # timeline 行 decision 三列不写入（§5.2）：权威源在账本，列位保留但不维护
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
    """决策库数据（设计 §四 · P5）：账本 confirm 全量跨批展示 + 本机确认卡（local_confirmed）
    语义保留——不再只读最新批，历史数据持续可见（§4.2 平台零窗）；
    薄壳 = archived_project_cards / archived_topic_cards（组装单源，T1 迁出——
    项目视图 dynamics 端点同一读数，R1 不另立口径；响应逐字段零变化——pytest 面钉）。"""
    latest_batch = _latest_delivery_batch(db)
    return {"batch_id": latest_batch.batch_id if latest_batch else "",
            "projects": archived_project_cards(db),
            "topics": archived_topic_cards(db)}


@router.get("/export/decisions")
def export_decisions_csv(
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """决策回推.csv（协议 §三 7 列）——发包同源，留调试/预览口（设计 §六）。"""
    text, _n, _ids = _decisions_csv_text(db)
    return _csv_response(io.StringIO(text), "decisions", "决策回推")
