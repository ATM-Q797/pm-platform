"""项目过程数据汇聚面定向回归层（#68/#71/#73/#74/#75 节，按批专节追加）。

覆盖层：增量门/否决出清（#68）、同步触发运算闸与卡面名称权威源（#73）、
数据回填组包与业务门/预检（#74/#75）。P2/P3/P4/P5 节已平移至 test_process_data_legacy.py
（批 决策库数据入项目视图-2026-12-18 T6 拆档——原档 907 行超 800 收口线）；
夹具 db_session/client 复用 conftest.py（无新增夹具）；本档 helper 与 legacy 档各持一份、互不 import。
各节验收判据见对应批档 §2/§5；本档头不钉计数与行号（round-5 #8）。
"""
from __future__ import annotations

# 批 #73 T1：本机同步链现在串联「重建主数据 → 裁定 → 增量重算」，一段回执必带 compute 读数。
# done = 重算完成（平台据此才拉交付）；夹具统一注入本值，非 done 三态另有专节用例钉。
COMPUTE_DONE = {"status": "done",
                "reads": {"new_mails": 0, "stock_mids": 0, "threads": 0,
                          "threadless": 0, "watermarks": "unchanged"}}


def _delivery_payload():
    return {
        "ok": True, "batch_id": "x", "delivered_at": "2026-12-15 12:00:00",
        "projects": [{
            "project_no": "P-D1", "project_name": "交付项目一", "platform_status": "进行中",
            "current_stage": "样机打样", "latest_dynamic": "最新动态一句", "email_count": 2,
            "timelines": [{"timeline_day": "2026-12-14", "timeline_summary": "日摘要",
                           "key_owner": "张三", "mail_subject": "主题",
                           "message_ids": ["m1", "m2"]}],
        }],
        "topics": [{
            "topic_code": "cert", "topic_name": "认证与合规", "latest_dynamic": "专题动态",
            "email_count": 1, "confirm_status": "auto",
            "timelines": [{"timeline_day": "2026-12-14", "timeline_summary": "t",
                           "mail_subject": "s", "key_owner": "李四", "message_ids": ["m1"]}],
        }],
        "reference": [],
    }


def _seed_delivery(client, monkeypatch, payload=None):
    """同步一次交付数据（mock 本机接口）；返回 (sync_send 回执, 捕获的 multipart body)。"""
    import app.routers.process_data as pd
    client.post("/api/sync-endpoints", json={
        "platform_id": "pm-p5", "system_host": "127.0.0.1", "system_port": 8765})

    class _Post:
        status_code = 200
        def json(self):
            return {"batch_id": "b", "accepted": True, "added": 0, "updated": 0, "deleted": 0,
                    "compute": COMPUTE_DONE}

    class _Get:
        status_code = 200
        def json(self):
            return payload or _delivery_payload()

    captured = {}

    def _post(url, content=None, headers=None, timeout=None, **_kw):
        # 批 #72 起 sync-send 在落表成功后会回调本机 delivery-ack（同走 httpx.post，JSON 体）——
        # 捕获按 URL 分流：只捕获同步发包体；ack 请求体另列，不覆盖既有断言面
        if str(url).endswith("/api/platform/sync"):
            captured["body"] = content or b""
        else:
            captured.setdefault("ack_bodies", []).append(content)
        return _Post()

    monkeypatch.setattr(pd.httpx, "post", _post)
    monkeypatch.setattr(pd.httpx, "get", lambda url, params=None, timeout=None: _Get())
    body = client.post("/api/process-data/sync-send", json={}).json()
    return body, captured


# ── 批 #68：增量门（②）+ 否决出清（③）──

def test_sync_send_incremental_gate_skips_when_no_new_source(client, monkeypatch):
    """增量门（用户 2026-12-16 ②）：源指纹未变 → 不拉不覆盖，保留既有交付数据；
    指纹变化 → 重新拉取覆盖。摘要重算不改指纹（回执 fingerprint 为判据）。"""
    import app.routers.process_data as pd
    client.post("/api/sync-endpoints", json={
        "platform_id": "pm-gate", "system_host": "127.0.0.1", "system_port": 8765})
    gets = []
    state = {"fp": "fp-1"}

    class _Post:
        status_code = 200
        def json(self):
            return {"batch_id": "b", "accepted": True, "added": 0, "updated": 0, "deleted": 0,
                    "source_fingerprint": state["fp"], "compute": COMPUTE_DONE}

    def _get(url, params=None, timeout=None):
        gets.append(url)
        class _G:
            status_code = 200
            def json(self):
                return _delivery_payload()
        return _G()

    monkeypatch.setattr(pd.httpx, "post", lambda url, content=None, headers=None, timeout=None, **_kw: _Post())
    monkeypatch.setattr(pd.httpx, "get", _get)
    body1 = client.post("/api/process-data/sync-send", json={}).json()
    assert body1["ok"] is True and body1["delivery"]["projects"] == 1
    assert len(gets) == 1  # 首次拉取落表

    body2 = client.post("/api/process-data/sync-send", json={}).json()
    assert body2["ok"] is True
    assert body2["delivery"]["skipped"] == "no_new_data"
    assert body2["delivery"]["kept_batch_id"] == body1["batch_id"]
    assert len(gets) == 1  # 未再拉（不覆盖重拉）
    pj = client.get("/api/process-data/projects").json()
    assert pj["batch_id"] == body1["batch_id"]  # 既有批未被覆盖

    state["fp"] = "fp-2"  # 本地有新增 → 门放行
    body3 = client.post("/api/process-data/sync-send", json={}).json()
    assert body3["delivery"]["projects"] == 1
    assert len(gets) == 2
    assert client.get("/api/process-data/projects").json()["batch_id"] == body3["batch_id"]


def test_reject_display_cleans_rows_and_rebuilds_latest_dynamic(client, monkeypatch):
    """否决出清（用户 2026-12-16 ③）：否决日行清内容（角标仍显），
    有否决的卡「最新动态」取最新未否决日单句（不拼接多日——形态对齐原摘要，评审 round1 #1）。"""
    payload = _delivery_payload()
    payload["topics"][0]["latest_dynamic"] = "被否决信息残留动态"
    payload["topics"][0]["timelines"] = [
        {"timeline_day": "2026-12-15", "timeline_summary": "最新正常日摘要", "mail_subject": "s3",
         "key_owner": "张三", "message_ids": ["m3"]},
        {"timeline_day": "2026-12-14", "timeline_summary": "正常日摘要", "mail_subject": "s1",
         "key_owner": "李四", "message_ids": ["m1"]},
        {"timeline_day": "2026-12-13", "timeline_summary": "被否决日摘要", "mail_subject": "s2",
         "key_owner": "王五", "message_ids": ["m9"]},
    ]
    _seed_delivery(client, monkeypatch, payload)
    assert client.post("/api/process-data/decisions", json={
        "target_type": "topic", "target_code": "cert",
        "timeline_day": "2026-12-13", "decision": "reject"}).status_code == 200
    tp = client.get("/api/process-data/topics").json()["topics"][0]
    rows = {t["timeline_day"]: t for t in tp["timelines"]}
    assert rows["2026-12-13"]["timeline_summary"] == "" and rows["2026-12-13"]["mail_subject"] == ""
    assert rows["2026-12-14"]["timeline_summary"] == "正常日摘要"
    assert "被否决信息残留动态" not in tp["latest_dynamic"]
    assert tp["latest_dynamic"] == "最新正常日摘要"  # 多未否决日只取最新单句，不拼接


def test_reject_ledger_keeps_dynamic_clean_after_row_disappears(client, monkeypatch):
    """账本感知：被否决日的行随下批消失后（本机已摘链），卡最新动态仍由未否决日重建——
    不回带被否决内容（2026-12-16 ③ 的账本感知面）。"""
    _seed_delivery(client, monkeypatch)
    assert client.post("/api/process-data/decisions", json={
        "target_type": "topic", "target_code": "cert",
        "timeline_day": "2026-12-14", "decision": "reject"}).status_code == 200
    payload = _delivery_payload()
    payload["topics"][0]["latest_dynamic"] = "被否决信息残留动态"
    payload["topics"][0]["timelines"] = [
        {"timeline_day": "2026-12-15", "timeline_summary": "新日摘要", "mail_subject": "s3",
         "key_owner": "张三", "message_ids": ["m3"]}]
    _seed_delivery(client, monkeypatch, payload)
    tp = client.get("/api/process-data/topics").json()["topics"][0]
    assert "被否决信息残留动态" not in tp["latest_dynamic"]
    assert tp["latest_dynamic"] == "新日摘要"  # 无可见否决行也按账本重建


def test_local_confirmed_topic_card_in_archive(client, monkeypatch):
    """本机确认专题（local_confirmed，无平台 confirm 日）入决策库展示（批 #71，用户两问②）；
    /topics 汇聚页仍退场（#69 无待审日即退场）；平台确认卡照旧。"""
    payload = _delivery_payload()
    payload["topics"][0]["confirm_status"] = "local_confirmed"
    _seed_delivery(client, monkeypatch, payload)
    assert client.get("/api/process-data/topics").json()["topics"] == []
    arch = client.get("/api/process-data/archive").json()
    assert len(arch["topics"]) == 1
    card = arch["topics"][0]
    assert card["confirm_status"] == "local_confirmed"
    assert card["confirmed_by"] is None and card["confirmed_at"] is None
    assert card["timelines"] and card["timelines"][0]["timeline_day"] == "2026-12-14"


# ── 批 #73：同步触发运算闸（T1）+ 交付缺口暴露（T5）+ 卡面名称/状态权威源（T6）──
# COMPUTE_DONE 夹具在本档顶部定义（既有 sync-send 用例与本节同用，不二次定义）


def _q73_mock(client, monkeypatch, receipt_extra, gets, pid="pm-q73"):
    """发包 mock 工厂：receipt_extra 决定本机一段回执形态（compute 三态 / 整键缺失）；
    pid 逐用例独用（同 platform_id 重复建端点会 409）；返回 pd 模块（常量断言用）。"""
    import app.routers.process_data as pd
    client.post("/api/sync-endpoints", json={
        "platform_id": pid, "system_host": "127.0.0.1", "system_port": 8765})

    class _Post:
        status_code = 200
        def json(self):
            return {"batch_id": "b", "accepted": True, "added": 0, "updated": 0, "deleted": 0,
                    **receipt_extra}

    def _get(url, params=None, timeout=None):
        gets.append(url)
        class _G:
            status_code = 200
            def json(self):
                return _delivery_payload()
        return _G()

    monkeypatch.setattr(pd.httpx, "post",
                        lambda url, content=None, headers=None, timeout=None, **_kw: _Post())
    monkeypatch.setattr(pd.httpx, "get", _get)
    return pd


def test_sync_send_compute_busy_skips_delivery(client, monkeypatch):
    """T1 业务门：本机 compute=busy（后台作业占用，未重算）→ 本次不拉交付——
    把上一次运算的旧结果当本次结果呈现正是用户 2026-12-17 裁定②要消灭的形态。"""
    gets = []
    _q73_mock(client, monkeypatch, {"compute": {"status": "busy", "reason": "本机后台作业进行中"}}, gets)
    body = client.post("/api/process-data/sync-send", json={}).json()
    assert body["ok"] is True                       # 包已入档，不算发包失败
    assert body["delivery"]["skipped"] == "compute_busy"
    assert "再点一次" in body["delivery"]["reason"]
    assert gets == []                               # 未拉交付
    assert client.get("/api/process-data/projects").json()["projects"] == []


def test_sync_send_compute_error_and_missing_skip(client, monkeypatch):
    """T1：本机重算失败 / 旧版本本机无 compute 读数 → 同样不拉交付，原因可读上浮。"""
    gets = []
    _q73_mock(client, monkeypatch,
              {"compute": {"status": "error", "reason": "RuntimeError: 保留制守卫失败"}}, gets)
    b1 = client.post("/api/process-data/sync-send", json={}).json()
    assert b1["delivery"]["skipped"] == "compute_error"
    assert "保留制守卫失败" in b1["delivery"]["reason"]

    _q73_mock(client, monkeypatch, {}, gets, pid="pm-q73c")   # 无 compute 键（旧版本机）
    gets_before = len(gets)
    b2 = client.post("/api/process-data/sync-send", json={}).json()
    assert b2["delivery"]["skipped"] == "compute_missing"
    assert "本机版本过旧" in b2["delivery"]["reason"]
    assert len(gets) == gets_before                 # 仍未拉交付


def test_sync_send_params_carry_compute_and_timeout(client, monkeypatch):
    """T1 契约面：请求参数.json 携带 compute=increment（用户裁定②「下发几个包还有运算要求」），
    发包超时用 SYNC_COMPUTE_TIMEOUT（重算分钟级，不再是 30s）。"""
    import app.routers.process_data as pd
    client.post("/api/sync-endpoints", json={
        "platform_id": "pm-q73t", "system_host": "127.0.0.1", "system_port": 8765})
    captured = {}

    class _Post:
        status_code = 200
        def json(self):
            return {"batch_id": "b", "accepted": True, "added": 0, "updated": 0, "deleted": 0,
                    "compute": COMPUTE_DONE}

    def _post(url, content=None, headers=None, timeout=None, **_kw):
        if str(url).endswith("/api/platform/sync"):
            captured["body"] = content or b""
            captured["timeout"] = timeout
        return _Post()

    class _G:
        status_code = 200
        def json(self):
            return _delivery_payload()

    monkeypatch.setattr(pd.httpx, "post", _post)
    monkeypatch.setattr(pd.httpx, "get", lambda url, params=None, timeout=None: _G())
    body = client.post("/api/process-data/sync-send", json={}).json()
    assert '"compute": "increment"' in captured["body"].decode("utf-8", "ignore")
    assert captured["timeout"] == pd.SYNC_COMPUTE_TIMEOUT
    assert body["delivery"]["projects"] == 1        # done 态正常拉交付


def test_store_delivery_surfaces_name_gaps(client, monkeypatch):
    """T5：本机载荷 name_gaps（主数据缺名项目号）随落表摘要上浮到平台状态条，不静默。"""
    import app.routers.process_data as pd
    client.post("/api/sync-endpoints", json={
        "platform_id": "pm-q73g", "system_host": "127.0.0.1", "system_port": 8765})

    class _Post:
        status_code = 200
        def json(self):
            return {"batch_id": "b", "accepted": True, "added": 0, "updated": 0, "deleted": 0,
                    "compute": COMPUTE_DONE}

    class _G:
        status_code = 200
        def json(self):
            p = _delivery_payload()
            p["name_gaps"] = ["91"]
            return p

    monkeypatch.setattr(pd.httpx, "post",
                        lambda url, content=None, headers=None, timeout=None, **_kw: _Post())
    monkeypatch.setattr(pd.httpx, "get", lambda url, params=None, timeout=None: _G())
    body = client.post("/api/process-data/sync-send", json={}).json()
    assert body["delivery"]["name_gaps"] == ["91"]


def test_project_card_name_status_prefer_platform_master(client, monkeypatch, db_session):
    """T6（用户裁定①③）：交付快照名称/状态为空 → 卡面取平台 project 主数据现行值——
    主数据权威在平台侧，显示面不再依赖本机陈旧快照。"""
    from app.models import Project
    payload = _delivery_payload()
    payload["projects"][0]["project_name"] = ""
    payload["projects"][0]["platform_status"] = ""
    _seed_delivery(client, monkeypatch, payload)
    db_session.add(Project(code="P-D1", name="平台主数据名", category="新需求", owner="张三",
                           market="国内", status="已完成"))
    db_session.commit()
    p = client.get("/api/process-data/projects").json()["projects"][0]
    assert p["project_name"] == "平台主数据名"
    assert p["platform_status"] == "已完成"
    r = client.post("/api/process-data/decisions", json={
        "target_type": "project", "target_code": "P-D1",
        "timeline_day": "2026-12-14", "decision": "confirm"})
    assert r.status_code == 200
    ap = client.get("/api/process-data/archive").json()["projects"][0]
    assert ap["project_name"] == "平台主数据名"      # 决策库同口径



def test_merged_snapshot_empty_name_keeps_earlier_batch_name(client, monkeypatch):
    """T6：跨批合并空值不覆盖非空值——批 2 的空名快照不得盖掉批 1 的有效名称
    （#73 诊断的「101/104 白天批有名字、23:16 空名批盖掉」路径封堵）。
    平台 project 表无 P-D1 行 → 主数据优先面不命中，考验的正是快照聚合层。"""
    import app.routers.process_data as pd
    client.post("/api/sync-endpoints", json={
        "platform_id": "pm-q73m", "system_host": "127.0.0.1", "system_port": 8765})
    seen = {"n": 0}

    class _Post:
        status_code = 200
        def json(self):
            return {"batch_id": "q73-%d" % seen["n"], "accepted": True, "added": 0,
                    "updated": 0, "deleted": 0, "compute": COMPUTE_DONE}

    def _post(url, content=None, headers=None, timeout=None, **_kw):
        if str(url).endswith("/api/platform/sync"):
            seen["n"] += 1
        return _Post()

    def _get(url, params=None, timeout=None):
        p = _delivery_payload()
        if seen["n"] == 2:
            p["projects"][0]["project_name"] = ""
            p["projects"][0]["platform_status"] = ""

        class _G:
            status_code = 200
            def json(self):
                return p
        return _G()

    monkeypatch.setattr(pd.httpx, "post", _post)
    monkeypatch.setattr(pd.httpx, "get", _get)
    client.post("/api/process-data/sync-send", json={})
    client.post("/api/process-data/sync-send", json={})
    assert seen["n"] == 2                            # 两批确已落账（同秒两发靠微秒批次号分开）
    pj = client.get("/api/process-data/projects").json()["projects"]
    assert len(pj) == 1
    assert pj[0]["project_name"] == "交付项目一"
    assert pj[0]["platform_status"] == "进行中"


# ── 批 #87：同步链异步作业化（受理即回 + 轮询终态化；用例 1/4/7/8/9/10 + AC1/AC3/AC5/AC6）──

def test_sync_send_accepts_instantly_with_batch_and_receipt_budget(client, monkeypatch):
    """用例 1（AC1）：受理即回——发包响应不带全量交付、带 batch_id；请求超时 == 受理预算 60s。"""
    import app.routers.process_data as pd
    client.post("/api/sync-endpoints", json={
        "platform_id": "pm-q87a", "system_host": "127.0.0.1", "system_port": 8765})

    class _Post:
        status_code = 200
        def json(self):
            return {"batch_id": "b", "accepted": True, "added": 1, "updated": 0, "deleted": 0,
                    "job": {"queued": True, "job_id": "7"}}

    captured = {}

    def _post(url, content=None, headers=None, timeout=None, **_kw):
        if str(url).endswith("/api/platform/sync"):
            captured["timeout"] = timeout
        return _Post()

    monkeypatch.setattr(pd.httpx, "post", _post)
    body = client.post("/api/process-data/sync-send", json={}).json()
    assert body["ok"] is True and body["status"] == "accepted"
    assert body["batch_id"] != ""
    assert "delivery" not in body or body["delivery"] is None   # 受理段不拉交付（无运算等待）
    assert captured["timeout"] == pd.SYNC_COMPUTE_TIMEOUT == 60.0   # 受理预算（600→60 回落，AC8）


def test_sync_send_rejected_pack_fails_immediately_no_polling(client, monkeypatch):
    """用例 4 平台侧：契约闸败（accepted=False）→ 受理段即时 failed 终态（无后台可等）。"""
    import app.routers.process_data as pd
    client.post("/api/sync-endpoints", json={
        "platform_id": "pm-q87r", "system_host": "127.0.0.1", "system_port": 8765})

    class _Resp:
        status_code = 200
        def json(self):
            return {"batch_id": "b", "accepted": False, "code": "E2001",
                    "reason": "表头契约不符", "added": 0, "updated": 0, "deleted": 0}

    monkeypatch.setattr(pd.httpx, "post", lambda url, content=None, headers=None, timeout=None, **_kw: _Resp())
    body = client.post("/api/process-data/sync-send", json={}).json()
    assert body["ok"] is False and body["status"] == "failed"
    assert "E2001" in body["error"]
    st = client.get(f"/api/process-data/sync-jobs/{body['batch_id']}").json()
    assert st["status"] == "failed"   # 行已落 failed（终态行轮询直接回，零外部调用）


def test_poll_finalize_terminal_and_no_local_touch_after_done(client, monkeypatch):
    """用例 7（AC3/AC5 链形）：accepted → 本机 done → 拉取→落库→ACK→done+摘要；
    终态后轮询读平台行不再触本机（零外部调用）。"""
    import app.routers.process_data as pd
    import app.routers.process_data_sync_jobs as sj
    client.post("/api/sync-endpoints", json={
        "platform_id": "pm-q87f", "system_host": "127.0.0.1", "system_port": 8765})

    class _Post:
        status_code = 200
        def json(self):
            return {"batch_id": "b", "accepted": True, "added": 1, "updated": 0, "deleted": 0,
                    "job": {"queued": True, "job_id": "9"}}

    local_calls = {"status": 0, "delivery": 0, "ack": 0}
    state = {"local": "running"}

    def _post(url, content=None, headers=None, timeout=None, **_kw):
        s = str(url)
        if s.endswith("/api/platform/sync"):
            return _Post()
        if s.endswith("/api/platform/delivery-ack"):
            local_calls["ack"] += 1
            class _Ack:
                status_code = 200
                def json(self):
                    return {"ok": True}
            return _Ack()
        return _Post()

    def _get(url, params=None, timeout=None):
        s = str(url)
        if s.endswith("/api/platform/job-status"):
            local_calls["status"] += 1
            class _JS:
                status_code = 200
                def json(self):
                    if state["local"] != "done":
                        return {"status": "running"}
                    return {"status": "done", "reads": {"threads": 3, "new_mails": 1},
                            "source_fingerprint": "d" * 64}
            return _JS()
        if s.endswith("delivery"):
            local_calls["delivery"] += 1
            return _Deliv()
        class _X:
            status_code = 200
            def json(self):
                return _delivery_payload()
        return _X()

    class _Deliv:
        status_code = 200
        def json(self):
            return _delivery_payload()

    monkeypatch.setattr(pd.httpx, "post", _post)
    monkeypatch.setattr(pd.httpx, "get", _get)
    body = client.post("/api/process-data/sync-send", json={}).json()
    assert body["status"] == "accepted"
    batch = body["batch_id"]

    st1 = client.get(f"/api/process-data/sync-jobs/{batch}").json()
    assert st1["status"] == "accepted" and st1["phase"] == "running"   # 子态瞬态可读（US3 阶段标签）
    assert st1["label"] == "已受理 · 本机运算中"

    state["local"] = "done"
    st2 = client.get(f"/api/process-data/sync-jobs/{batch}").json()
    assert st2["status"] == "done"                       # done → 拉取→落库→ACK→done（惰性 finalize）
    assert st2["label"] == "同步完成"
    assert st2["delivery"]["projects"] == 1              # 落表摘要与现行等价（AC3）
    assert st2["compute_reads"]["reads"]["threads"] == 3  # 本机重算读数上浮（§3.4）
    assert local_calls["ack"] == 1                       # ACK 回调已发

    before = dict(local_calls)
    st3 = client.get(f"/api/process-data/sync-jobs/{batch}").json()
    assert st3["status"] == "done" and st3["delivery"]["projects"] == 1
    assert local_calls == before   # 终态行直接回——不再触本机（§3.3 零外部调用）


def test_poll_not_found_three_strikes_fails(client, monkeypatch):
    """用例 8：连续 3 次本机 not_found → failed(local_lost)；不足 3 次回 accepted 继续轮询。"""
    import app.routers.process_data as pd
    client.post("/api/sync-endpoints", json={
        "platform_id": "pm-q87n", "system_host": "127.0.0.1", "system_port": 8765})

    class _Post:
        status_code = 200
        def json(self):
            return {"batch_id": "b", "accepted": True, "added": 0, "updated": 0, "deleted": 0,
                    "job": {"queued": True, "job_id": "11"}}

    class _JS:
        status_code = 200
        def json(self):
            return {"status": "not_found"}

    monkeypatch.setattr(pd.httpx, "post", lambda url, content=None, headers=None, timeout=None, **_kw: _Post())
    monkeypatch.setattr(pd.httpx, "get", lambda url, params=None, timeout=None: _JS())
    batch = client.post("/api/process-data/sync-send", json={}).json()["batch_id"]
    st1 = client.get(f"/api/process-data/sync-jobs/{batch}").json()
    st2 = client.get(f"/api/process-data/sync-jobs/{batch}").json()
    assert st1["status"] == "accepted" and st2["status"] == "accepted"   # 不足 3 次继续轮询
    st3 = client.get(f"/api/process-data/sync-jobs/{batch}").json()
    assert st3["status"] == "failed"
    assert "本机查无此作业" in st3["error"]   # local_lost 可读原因 + 重发指引（§3.3）


def test_poll_total_limit_times_out_with_guidance(client, monkeypatch):
    """用例 9：作业龄超 1800s → failed(timeout) + 重试指引（US2-4 明确终止态）。"""
    import app.routers.process_data as pd
    from datetime import datetime, timedelta
    from app.models import SyncJob
    client.post("/api/sync-endpoints", json={
        "platform_id": "pm-q87t", "system_host": "127.0.0.1", "system_port": 8765})

    class _Post:
        status_code = 200
        def json(self):
            return {"batch_id": "b", "accepted": True, "added": 0, "updated": 0, "deleted": 0,
                    "job": {"queued": True, "job_id": "12"}}

    monkeypatch.setattr(pd.httpx, "post", lambda url, content=None, headers=None, timeout=None, **_kw: _Post())
    batch = client.post("/api/process-data/sync-send", json={}).json()["batch_id"]
    # 直改行的 created_at 模拟作业龄（不睡 30 分钟）：override 是生成器函数，next() 取请求级会话
    db = next(next(iter(client.app.dependency_overrides.values()))())
    try:
        row = db.query(SyncJob).filter(SyncJob.batch_id == batch).one()
        row.created_at = datetime.now() - timedelta(seconds=pd_sync_jobs_limit())
        db.commit()
    finally:
        db.close()
    st = client.get(f"/api/process-data/sync-jobs/{batch}").json()
    assert st["status"] == "failed" and "作业超时" in st["error"]
    assert "重发一次" in st["error"] and st["label"] == "同步超时"


def pd_sync_jobs_limit():
    from app.routers.process_data_sync_jobs import JOB_TOTAL_LIMIT_S
    return JOB_TOTAL_LIMIT_S


def test_poll_pulling_reenters_finalize_idempotent(client, monkeypatch):
    """用例 10：pulling 态重轮询 → finalize 重入成功（同批落库先清后写、ACK 幂等）。"""
    import app.routers.process_data as pd
    client.post("/api/sync-endpoints", json={
        "platform_id": "pm-q87p", "system_host": "127.0.0.1", "system_port": 8765})

    class _Post:
        status_code = 200
        def json(self):
            return {"batch_id": "b", "accepted": True, "added": 0, "updated": 0, "deleted": 0,
                    "job": {"queued": True, "job_id": "13"}}

    acks = {"n": 0}
    state = {"deliveries": 0, "fail_first": True}

    def _post(url, content=None, headers=None, timeout=None, **_kw):
        if str(url).endswith("/api/platform/delivery-ack"):
            acks["n"] += 1
            class _Ack:
                status_code = 200
                def json(self):
                    return {"ok": True}
            return _Ack()
        return _Post()

    def _get(url, params=None, timeout=None):
        if str(url).endswith("/api/platform/job-status"):
            class _JS:
                status_code = 200
                def json(self):
                    return {"status": "done", "reads": {"threads": 1},
                            "source_fingerprint": "e" * 64}
            return _JS()
        state["deliveries"] += 1
        if state["fail_first"]:
            state["fail_first"] = False
            import httpx as _hx
            raise _hx.ConnectError("refused")   # 第一拍拉取失败 → pulling + delivery_error
        class _D:
            status_code = 200
            def json(self):
                return _delivery_payload()
        return _D()

    monkeypatch.setattr(pd.httpx, "post", _post)
    monkeypatch.setattr(pd.httpx, "get", _get)
    batch = client.post("/api/process-data/sync-send", json={}).json()["batch_id"]
    st1 = client.get(f"/api/process-data/sync-jobs/{batch}").json()
    assert st1["status"] == "pulling" and st1["delivery_error"] and "无法连接" in st1["delivery_error"]
    st2 = client.get(f"/api/process-data/sync-jobs/{batch}").json()
    assert st2["status"] == "done" and st2["delivery"]["projects"] == 1   # 重入成功（重拉安全）
    assert state["deliveries"] == 2
    assert acks["n"] == 1   # ACK 幂等：只对成功落库那一拍回调一次


def test_poll_unknown_batch_returns_failed_shape(client):
    """用例 8 伴随（§3.3 行不存在行）：查无此批 → 200 failed 形（不 500、不外呼）。"""
    r = client.get("/api/process-data/sync-jobs/no-such-batch-87")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "failed" and "查无此同步批记录" in body["error"]


def test_active_endpoint_returns_latest_nonterminal(client, monkeypatch):
    """§3.3 伴随端点：active = 最新一条非终态行（前端挂载恢复 US3-4）；无则空形。"""
    import app.routers.process_data as pd
    empty = client.get("/api/process-data/sync-jobs/active").json()
    assert empty["batch_id"] == "" and empty["status"] == ""
    client.post("/api/sync-endpoints", json={
        "platform_id": "pm-q87ac", "system_host": "127.0.0.1", "system_port": 8765})

    class _Post:
        status_code = 200
        def json(self):
            return {"batch_id": "b", "accepted": True, "added": 0, "updated": 0, "deleted": 0,
                    "job": {"queued": True, "job_id": "14"}}

    class _JS:
        status_code = 200
        def json(self):
            return {"status": "running"}

    monkeypatch.setattr(pd.httpx, "post", lambda url, content=None, headers=None, timeout=None, **_kw: _Post())
    monkeypatch.setattr(pd.httpx, "get", lambda url, params=None, timeout=None: _JS())
    batch = client.post("/api/process-data/sync-send", json={}).json()["batch_id"]
    active = client.get("/api/process-data/sync-jobs/active").json()
    assert active["batch_id"] == batch and active["status"] == "accepted"
