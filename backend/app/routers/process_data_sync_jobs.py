"""平台同步作业域路由（批 #87 · 长度处置第二刀外移 · 端点路径/行为/契约零变化）。

外移来源 = backend/app/routers/process_data.py 的作业域（受理分类落账 / 轮询代理分派 /
惰性 finalize / 作业行读数面，约 430 行）：process_data.py 原档外移 backfill 域后仍越 800
收口线（R10：先批内拆分，不让异步化把超线档留给收口），本档承接后主档收敛到组装面。
约束（与 backfill 外移同款）：共享 helper（_fetch_delivery / _store_delivery /
_latest_delivery_batch）经 `process_data` 模块**属性**访问（晚绑定）；httpx 为模块单例——
既有用例 `monkeypatch.setattr(pd.httpx, "post", …)` 改的是 httpx 模块属性，本档自 import
httpx 同样受 patch（monkeypatch 型用例不破）。判据与文案逐字平移，零语义改动。
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import require_role
from app.database import get_db
from app.models import SyncEndpoint, SyncJob, User
from app.schemas.sync_endpoint import SyncJobStatusOut
from app.routers import process_data as _pd

router = APIRouter(prefix="/api/process-data", tags=["项目过程数据汇聚"])

# 作业总时限（设计档 §4 表）：作业龄超此值 → failed(timeout) + 重试指引（US2-4 明确终止态）
JOB_TOTAL_LIMIT_S = 1800
# not_found 三振（§3.3）：连续 3 次本机查无作业 → failed(local_lost)
MISS_LIMIT = 3

_SYNC_LABELS = {
    "sending": "发包中…",
    "pulling": "运算完成 · 拉取交付中",
    "done": "同步完成",
    "failed": "同步失败",
}


def _job_age_s(row: SyncJob) -> int:
    """作业龄秒数（总时限判据；created_at 读不到按 0——不减龄，由总时限支兜底）。"""
    if row.created_at is None:
        return 0
    return max(0, int((datetime.now() - row.created_at).total_seconds()))


def _load_json(v):
    """Text(JSON) 列 → dict/list；取不出返回 None（无默认业务值，调用方决定空形）。"""
    try:
        out = json.loads(v or "null")
        return out if isinstance(out, (dict, list)) else None
    except Exception:  # noqa: BLE001
        return None


def cleanup_expired_jobs(db: Session) -> None:
    """sync_jobs 留存 7 天（决策 6）：新同步时机顺带删除 7 天前的**终态**行（机会性，无调度器；
    非终态行永不触碰——行缺失 = 本批从未落账，轮询按「查无此批」呈可读失败）。"""
    cutoff = datetime.now() - timedelta(days=7)
    db.query(SyncJob).filter(
        SyncJob.status.in_(("done", "failed")), SyncJob.finalized_at.isnot(None),
        SyncJob.finalized_at < cutoff).delete(synchronize_session=False)
    db.commit()


def job_out(row: SyncJob, phase: str = "") -> dict:
    """SyncJob 行 → SyncJobStatusOut 形（含七态 label）。phase = accepted 子态**瞬态读数**
    （轮询当拍本机 job-status 分类，不落库——§3.1 行级状态机只有五态）。"""
    out = {
        "batch_id": row.batch_id,
        "status": row.status,
        "phase": "",
        "label": _SYNC_LABELS.get(row.status, row.status),
        "elapsed": _job_age_s(row),
        "receipt": _load_json(row.first_receipt) or {},
        "compute_reads": _load_json(row.compute_reads) or {},
        "delivery": _load_json(row.delivery),
        "delivery_error": (row.error or "") if row.status == "pulling" else None,
        "error": (row.error or "") if row.status == "failed" else None,
        "finalized_at": row.finalized_at,
    }
    if row.status == "accepted" and phase in ("queued", "running"):
        out["phase"] = phase
        out["label"] = "已受理 · 排队中（本机有作业在先）" if phase == "queued" else "已受理 · 本机运算中"
    elif row.status == "failed" and "超时" in (row.error or ""):
        out["label"] = "同步超时"
    return out


def accept_local_receipt(db: Session, row: SyncJob, receipt: dict) -> None:
    """受理回执分类落账（§2.4 矩阵 · 分类键 = 回执标记，非「有无 job 键」猜测）：
    - 带 `job` 键（新包受理）→ status=accepted（子态留空——下拍轮询调本机 job-status 分类）；
    - 带 `idempotent: true`（幂等回放）→ 直接终态 done，delivery 记 skipped=accept_no_job
      （数据已入档过，不拉不覆盖——增量门语义保守侧）；
    - 旧机快响（compute.status=done 无 job 键）→ 同步收尾：过增量门（指纹比对）后直接拉交付
      落库 ACK（旧机在 60s 受理窗内算完的交付是新鲜结果，该拉）；
    - 其余（compute 非 done/skipped/missing——含 60s 掐断形）→ 终态 done + skipped 可读降级，
      reason 按「本机版本过旧」与瞬态形分流（round2 附带裁定：同指 60s 掐断的版本差形指引升级，
      非版本差的瞬态形保留「稍后再点」）。
    落账即 commit（受理段持久化第一拍）。"""
    receipt_store = dict(receipt or {})
    cm = receipt_store.get("compute") if isinstance(receipt_store.get("compute"), dict) else None
    cm_status = str((cm or {}).get("status") or "")
    row.first_receipt = json.dumps(receipt_store, ensure_ascii=False)
    if receipt_store.get("job"):
        row.status = "accepted"
        row.updated_at = datetime.now()
        db.commit()
        return
    if receipt_store.get("idempotent") is True:
        row.status = "done"
        row.finalized_at = datetime.now()
        row.delivery = json.dumps({"skipped": "accept_no_job",
                                   "reason": "本机幂等回放（同批已入档）——数据已入档过，不重复运算与拉取（增量幂等安全）"},
                                  ensure_ascii=False)
        db.commit()
        return
    if cm_status == "done":
        # 旧机快响：按现行串行语义过闸拉取（finalize 链同 §3.2——增量门 + 拉取 + 落库 + ACK）
        row.status = "pulling"
        row.compute_reads = json.dumps({"reads": (cm or {}).get("reads") or {},
                                        "source_fingerprint": receipt_store.get("source_fingerprint") or ""},
                                       ensure_ascii=False)
        db.commit()
        run_finalize(db, row)
        return
    # compute 非 done：本次交付数据未刷新——不拉交付（R8 旧结果不冒充新结果），终态 done + skipped
    if cm_status == "":
        _why = "本机未回显 compute 读数——本机版本过旧（无受理即回执）——请升级本机"
        _skipped = "compute_missing"
    elif cm_status == "busy":
        _why = "本机后台作业进行中，本次同步未触发重算——请稍后再点一次「数据同步」"
        _skipped = "compute_busy"
    else:
        _why = "本机重算失败：%s" % ((cm or {}).get("reason") or "原因未回显")
        _skipped = "compute_error"
    row.status = "done"
    row.finalized_at = datetime.now()
    row.delivery = json.dumps({"skipped": _skipped,
                               "reason": _why + "——本次不拉交付（旧结果不冒充新结果）"},
                              ensure_ascii=False)
    db.commit()


def endpoint_alive(db: Session, row: SyncJob):
    """作业的端点行存在性前置闸（评审 round-1 #4 / §3.3 分派行）：缺失 → failed(endpoint_missing)
    可读文案 + 200 failed 体（不 500、不外呼本机）；返回 (endpoint_row|None, failure_out|None)。"""
    ep = db.get(SyncEndpoint, row.endpoint_id) if row.endpoint_id is not None else None
    if ep is not None:
        return ep, None
    row.status = "failed"
    row.finalized_at = datetime.now()
    row.error = ("作业端点已被删除——本机查询与交付拉取无法继续；"
                 "重建端点后请重发一次「数据同步」（增量幂等，安全）")
    db.commit()
    return None, job_out(row)


def job_timeout_guard(db: Session, row: SyncJob):
    """总时限闸（§3.3）：sending/accepted 龄 ≥1800s → failed(timeout) + 可读指引。"""
    if row.status not in ("sending", "accepted") or _job_age_s(row) < JOB_TOTAL_LIMIT_S:
        return None
    was = row.status
    row.status = "failed"
    row.finalized_at = datetime.now()
    if was == "sending" or row.first_receipt is None:
        row.error = ("发包确认超时（30 分钟无进展）——发包可能未送达本机或中途中断，"
                     "请重发一次「数据同步」（增量幂等，安全）")
    else:
        row.error = ("作业超时（30 分钟未完成）——本机运算可能仍在后台进行，"
                     "可稍后重发一次「数据同步」（增量幂等，安全）")
    db.commit()
    return job_out(row)


def _call_job_status(ep: SyncEndpoint, batch_id: str):
    """本机 job-status 调用（§3.3：httpx 10s；网络瞬态返回 None 由调用方不计 miss）。"""
    url = "http://%s:%d/api/platform/job-status" % (ep.system_host, ep.system_port)
    try:
        resp = httpx.get(url, params={"platform_id": ep.platform_id, "system_key": ep.system_key,
                                      "batch_id": batch_id}, timeout=10.0)
        if resp.status_code != 200:
            return None
        obj = resp.json()
        return obj if isinstance(obj, dict) and isinstance(obj.get("status"), str) else None
    except Exception:  # noqa: BLE001 —— 网络瞬态 ≠ 作业丢失：不计 miss，总时限兜底终态
        return None


def _fetch_local_delivery(db: Session, ep: SyncEndpoint, batch_id: str, source_fingerprint: str = ""):
    """交付拉取与落库 + ACK（§3.2 finalize 内部链）：本体 = 既有 _fetch_delivery/_store_delivery
    平移调用（闸语义平移不复制 R4，经 process_data 模块属性晚绑定）；落库用调用方传入的请求
    会话；指纹载荷自带优先、作业回执兜底（现行「增量门指纹落 delivery_batches」同口径）。
    返回 (delivery_summary|None, delivery_error|None)。"""
    payload_d, err_d = _pd._fetch_delivery(ep, batch_id)
    if err_d:
        return None, err_d
    try:
        summary = _pd._store_delivery(db, batch_id, payload_d,
                                      source_fingerprint=str(payload_d.get("source_fingerprint") or source_fingerprint or ""))
    except Exception as exc:  # noqa: BLE001 —— 契约闭合：落表异常回可读原因（可重拉）
        db.rollback()
        return None, "交付数据落表失败：%s: %s" % (exc.__class__.__name__, exc)
    _ack_local(ep, batch_id)
    return summary, None


def _ack_local(ep: SyncEndpoint, batch_id: str) -> None:
    """S4-ack 回调（现行语义平移：失败不掀翻已落库数据——打印留排查痕，安全侧水位不推进）。"""
    try:
        ack_resp = httpx.post(
            "http://%s:%d/api/platform/delivery-ack" % (ep.system_host, ep.system_port),
            json={"platform_id": ep.platform_id, "system_key": ep.system_key, "batch_id": batch_id},
            timeout=30.0)
        ack_obj = ack_resp.json() if getattr(ack_resp, "status_code", 0) == 200 else {}
        if ack_obj.get("ok") is not True:
            print("[delivery-ack] 未确认（%s）：本机水位未推进，下次交付将退化为全量包" % str(ack_obj)[:200], flush=True)
    except Exception as ack_exc:  # noqa: BLE001
        print("[delivery-ack] 回调失败（%s: %s）：本机水位未推进，下次交付将退化为全量包"
              % (ack_exc.__class__.__name__, ack_exc), flush=True)


def run_finalize(db: Session, row: SyncJob) -> dict:
    """惰性 finalize（§3.2 收尾段 · R6 轮询请求内驱动 · pulling 可重入）：仅 accepted→done
    本机态后进入。链 = 增量门（同指纹 → skipped=no_new_data 保留既有批）→ 拉交付 → 落库
    （同批先清后写幂等）→ ACK（失败不掀翻落库）→ done。拉取/落表失败不标 failed——
    delivery_error 落行、status 停 pulling，下一拍轮询重入重拉（数据可恢复，§3.2）。
    计算闸（compute 非 done 不拉）在受理分类已过：进本函数的行必为 done/旧机快响/pulling 重入。"""
    ep, fail_out = endpoint_alive(db, row)
    if fail_out is not None:
        return fail_out
    reads = _load_json(row.compute_reads) or {}
    fp = str(reads.get("source_fingerprint") or "")
    latest = _pd._latest_delivery_batch(db)
    if fp and latest is not None and (latest.source_fingerprint or "") == fp:
        row.status = "done"
        row.finalized_at = datetime.now()
        row.delivery = json.dumps({"skipped": "no_new_data",
                                   "reason": "本地无新增（源指纹未变）——不覆盖重拉，保留既有交付数据",
                                   "kept_batch_id": latest.batch_id}, ensure_ascii=False)
        db.commit()
        return job_out(row)
    delivery_summary, delivery_error = _fetch_local_delivery(db, ep, row.batch_id, source_fingerprint=fp)
    if delivery_error:
        row.status = "pulling"
        row.error = delivery_error   # pulling 态 delivery_error（可重拉面，§3.2）
        db.commit()
        return job_out(row)
    row.status = "done"
    row.finalized_at = datetime.now()
    row.delivery = json.dumps(delivery_summary, ensure_ascii=False) if delivery_summary else None
    row.error = None
    db.commit()
    return job_out(row)


def fail_now(db: Session, row: SyncJob, error: str, receipt: dict | None = None) -> "SyncSendAccepted":
    """受理失败即终态（§3.2）：sync_job 落 failed + 现行文案，回 failed 受理契约。"""
    from app.schemas.sync_endpoint import SyncSendAccepted
    row.status = "failed"
    row.finalized_at = datetime.now()
    row.error = error
    if receipt is not None:
        row.first_receipt = json.dumps(receipt, ensure_ascii=False)
    db.commit()
    return SyncSendAccepted(ok=False, batch_id=row.batch_id, endpoint=row.platform_id,
                            status="failed", receipt=receipt or {}, error=error)


def sync_send_terminal(row: SyncJob) -> "SyncSendAccepted":
    """受理即终态的返回形（幂等回放/旧机快响内联收尾/60s 掐断形/受理失败）：契约单形——
    ok 随行态；delivery/delivery_error 携内联收尾结果（完成态摘要与现行等价，§3.4）。"""
    from app.schemas.sync_endpoint import SyncSendAccepted
    return SyncSendAccepted(ok=row.status != "failed", batch_id=row.batch_id,
                            endpoint=row.platform_id, status=row.status,
                            receipt=_load_json(row.first_receipt) or {},
                            delivery=_load_json(row.delivery),
                            delivery_error=(row.error or "") if row.status == "pulling" else None,
                            error=row.error if row.status == "failed" else None)


@router.get("/sync-jobs/active")
def sync_job_active(
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """最新一条非终态作业行（§3.3 伴随端点）：前端挂载恢复（US3-4）；无则空形。"""
    row = db.scalar(select(SyncJob).where(SyncJob.status.notin_(("done", "failed")))
                    .order_by(SyncJob.id.desc()))
    return job_out(row) if row is not None else SyncJobStatusOut().model_dump()


@router.get("/sync-jobs/{batch_id}")
def sync_job_status(
    batch_id: str,
    db: Session = Depends(get_db),
    user: User = Depends(require_role("admin")),
):
    """轮询代理端点（§3.3 · T4）：读 sync_job 行按状态分派；终态行直接回（零外部调用）。
    accepted → 调本机 job-status（10s）分类落账（done→pulling→finalize；error→failed 原因
    上浮；not_found 三振；网络瞬态不计 miss）；pulling → 重入 finalize（重拉安全）；
    sending → 只回行原文（出路 = 龄限 failed + 重发）；行不存在 → 200 failed 形（不 500、
    不外呼——行缺失 = 本批从未落账）。"""
    row = db.scalar(select(SyncJob).where(SyncJob.batch_id == batch_id))
    if row is None:
        return SyncJobStatusOut(
            batch_id=batch_id, status="failed",
            label="同步失败",
            error="平台查无此同步批记录——可能发包未完成落账，请重发一次「数据同步」（增量幂等，安全）",
        ).model_dump()
    guard = job_timeout_guard(db, row)
    if guard is not None:
        return SyncJobStatusOut(**guard).model_dump()
    if row.status in ("done", "failed"):
        return SyncJobStatusOut(**job_out(row)).model_dump()
    if row.status == "sending":
        # 在途发包可观测（评审 #1 (a) 分派行保留）；不外呼本机——受理回执未确认（受理分类
        # 未落账，无 idempotent/job 分类键可驱动本表分派）；出路 = 龄限 failed + 重发。
        return SyncJobStatusOut(**job_out(row)).model_dump()
    ep, fail_out = endpoint_alive(db, row)
    if fail_out is not None:
        return SyncJobStatusOut(**fail_out).model_dump()
    if row.status == "pulling":
        # pulling 可重入（R6）：重拉安全（同批落库先清后写、ACK 幂等）——崩溃后下一拍自然续做
        return SyncJobStatusOut(**run_finalize(db, row)).model_dump()
    # accepted：端点行存在 → 调本机 job-status 分类落账（§3.3 分类表）
    local = _call_job_status(ep, batch_id)
    if local is None:
        # 网络瞬态 ≠ 作业丢失：不计 miss，回 accepted 继续轮询，总时限兜底终态
        return SyncJobStatusOut(**job_out(row)).model_dump()
    st = local["status"]
    if st in ("queued", "running"):
        # 子态瞬态（§3.1 行级状态机无 phase 列）：当拍呈现，不落库
        return SyncJobStatusOut(**job_out(row, phase=st)).model_dump()
    if st == "error":
        row.status = "failed"
        row.finalized_at = datetime.now()
        row.error = str(local.get("reason") or "本机运算失败（原因未回显）")
        db.commit()
        return SyncJobStatusOut(**job_out(row)).model_dump()
    if st == "not_found":
        row.miss_count = (row.miss_count or 0) + 1
        if row.miss_count >= MISS_LIMIT:
            row.status = "failed"
            row.finalized_at = datetime.now()
            row.error = "本机查无此作业（可能已重启或记录轮替）——请重发一次「数据同步」（增量幂等，安全）"
            db.commit()
            return SyncJobStatusOut(**job_out(row)).model_dump()
        db.commit()
        return SyncJobStatusOut(**job_out(row)).model_dump()
    if st == "done":
        row.status = "pulling"
        row.compute_reads = json.dumps({"reads": local.get("reads") or {},
                                        "source_fingerprint": local.get("source_fingerprint") or ""},
                                       ensure_ascii=False)
        db.commit()
        return SyncJobStatusOut(**run_finalize(db, row)).model_dump()
    # 未知本机态：按 accepted 原样继续轮询（不臆造终态）
    return SyncJobStatusOut(**job_out(row)).model_dump()
