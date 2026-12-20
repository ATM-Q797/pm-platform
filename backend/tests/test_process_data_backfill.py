"""平台数据回填下发定向回归层（批 #74/#75 节 · 批 #87 长度处置拆分落档）。

拆分来源 = test_process_data.py「批 #74：平台数据回填下发」节（批档 §2 机读清单正向形：
主档追加批 #87 新节后越 800 收口线，先拆回填节再承载新节）；端点本体已随同批外移
app/routers/process_data_backfill.py（monkeypatch 型用例不破——共享 helper 晚绑定）。
用例与断言原样平移零改动；夹具 db_session/client 复用 conftest.py；本档 helper
（COMPUTE_DONE/_delivery_payload/_seed_delivery）自持一份、与主档/legacy 档互不 import。
各节验收判据见对应批档 §2/§5；本档头不钉计数与行号。
"""

# 批 #73 T1：本机同步链现在串联「重建主数据 → 裁定 → 增量重算」，一段回执必带 compute 读数。
# done = 重算完成（平台据此才拉交付）；夹具统一注入本值（批 #87 起为旧机快响分类形态）。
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


# ── 批 #74：平台数据回填下发（backfill-send）──

def test_backfill_send_empty_ledger_refuses(client, monkeypatch):
    """#74 业务门：平台账本无交付数据 → 拒发（不下发空包防空覆盖本机暂存），原因可读。"""
    client.post("/api/sync-endpoints", json={
        "platform_id": "pm-b74e", "system_host": "127.0.0.1", "system_port": 8765})
    called = []
    monkeypatch.setattr("app.routers.process_data.httpx.post",
                        lambda *a, **k: called.append(1))
    body = client.post("/api/process-data/backfill-send", json={}).json()
    assert body["ok"] is False
    assert "先做一次" in body["error"] or "暂无交付数据" in body["error"]
    assert called == []                             # 未向本机发任何请求


def test_backfill_send_builds_current_truth_pack(client, monkeypatch):
    """#74：回填包 = 平台当前真值（跨批合并层）——含名称（#73 T6 口径）与日行 message_ids；
    下发体为 JSON（非 multipart，区别于同步包）；回执 ok 携包计数。"""
    import json as _json
    import app.routers.process_data as pd
    _seed_delivery(client, monkeypatch)               # 先造一批交付账本（mock 同步链）
    captured = {}

    class _Post:
        status_code = 200
        def json(self):
            return {"accepted": True, "staged": True, "projects": 1, "topics": 1,
                    "source_batch": "b", "path": "data/backfill/pack.json"}

    def _post(url, json=None, timeout=None, **_kw):
        captured["url"] = url
        captured["body"] = json
        captured["timeout"] = timeout
        return _Post()

    monkeypatch.setattr(pd.httpx, "post", _post)
    body = client.post("/api/process-data/backfill-send", json={
        "endpoint_id": client.get("/api/sync-endpoints").json()[0]["id"]}).json()
    assert body["ok"] is True
    # #74 评审 round-1 #7：pack 增携 batch_count / skipped_rejected → 逐字段断言不锁整 dict
    pk = body["pack"]
    assert pk["projects"] == 1 and pk["topics"] == 1 and pk["skipped_rejected"] == 0
    assert pk["batch_count"] >= 1 and pk["source_batch"]
    assert captured["url"].endswith("/api/platform/backfill")
    sent = captured["body"]
    assert sent["platform_id"] and "system_key" in sent   # 身份字段随体（本机 E1001 闸消费）
    pj = sent["projects"][0]
    assert pj["project_no"] == "P-D1" and pj["project_name"] == "交付项目一"
    assert pj["timelines"][0]["message_ids"] == ["m1", "m2"]
    assert pj["timelines"][0]["timeline_summary"] == "日摘要"
    tp = sent["topics"][0]
    assert tp["topic_code"] == "cert" and tp["timelines"][0]["message_ids"] == ["m1"]
    assert captured["timeout"] == 60.0                   # 不触发本机运算，短超时


def test_backfill_pack_excludes_rejected_days(client, monkeypatch):
    """#74 评审 round-1 #1（🔴）：账本 reject 的日行整行剔出回填包（含 message_ids，否则
    物化把被否决挂接重新插成 platform_confirmed，重置后本机再无归因面可撤）；
    skipped_rejected 计数上浮不静默；batch_count 携账本批数（评审 #7）。"""
    import app.routers.process_data as pd
    _seed_delivery(client, monkeypatch)
    r = client.post("/api/process-data/decisions", json={
        "target_type": "project", "target_code": "P-D1",
        "timeline_day": "2026-12-14", "decision": "reject"})
    assert r.status_code == 200
    sent = {}

    class _Post:
        status_code = 200
        def json(self):
            return {"accepted": True, "staged": True}

    def _post(url, json=None, timeout=None, **_kw):
        sent["body"] = json
        return _Post()

    monkeypatch.setattr(pd.httpx, "post", _post)
    body = client.post("/api/process-data/backfill-send", json={}).json()
    assert body["ok"] is True
    pj = sent["body"]["projects"][0]
    assert pj["project_no"] == "P-D1"
    assert pj["timelines"] == []                    # 否决日整行剔除（摘要+挂接同灭）
    assert body["pack"]["skipped_rejected"] == 1
    assert sent["body"]["batch_count"] >= 1 and body["pack"]["batch_count"] == sent["body"]["batch_count"]


def test_backfill_send_all_days_rejected_refuses(client, monkeypatch):
    """#74 评审 round-2 #3（🔴）：账本日行**全部**被否决 → 卡数非空而可回填日行为零的
    空壳包拒发（旧「卡皆空」门拦不住此形，照发会清掉本机有效暂存——恰是本批要防的场景）。"""
    import app.routers.process_data as pd
    _seed_delivery(client, monkeypatch)
    for tgt, code in (("project", "P-D1"), ("topic", "cert")):
        assert client.post("/api/process-data/decisions", json={
            "target_type": tgt, "target_code": code,
            "timeline_day": "2026-12-14", "decision": "reject"}).status_code == 200
    called = []
    monkeypatch.setattr(pd.httpx, "post", lambda *a, **k: called.append(1))
    body = client.post("/api/process-data/backfill-send", json={}).json()
    assert body["ok"] is False
    assert "被否决" in body["error"]            # 否决数入句（round-4 #9 改「N 日被否决、剔除后无有内容…」）
    assert called == []                            # 未向本机发任何请求（暂存不被覆盖）


def test_backfill_send_zero_veto_no_days_refuses(client, monkeypatch):
    """#74 评审 round-3 #1（🟡）：卡存在但零日行、且**零否决** → 空壳门必须说
    「账本无可回填日行/先做一次数据同步」，不得写「全部已被否决」——误导操作员
    去撤销一个从未存在的否决（R8：门理由点名被冒犯的输入，AC15 原因可读）。"""
    import app.routers.process_data as pd
    payload = _delivery_payload()
    for grp in ("projects", "topics"):
        for card in payload.get(grp) or []:
            card["timelines"] = []
    _seed_delivery(client, monkeypatch, payload)
    called = []
    monkeypatch.setattr(pd.httpx, "post", lambda *a, **k: called.append(1))
    body = client.post("/api/process-data/backfill-send", json={}).json()
    assert body["ok"] is False
    assert "无可回填日行" in body["error"] and "被否决" not in body["error"]
    assert called == []                            # 未向本机发任何请求


def test_backfill_send_dry_run_previews_without_post(client, monkeypatch):
    """#75 C2（round-5 #2）：dry_run=true → 组包预检回计数、零 POST 不碰本机暂存
    （旧实现吞该键：预检成实发，覆盖暂存 = 空壳门同损害面的新入口）。"""
    import app.routers.process_data as pd
    _seed_delivery(client, monkeypatch)
    called = []
    monkeypatch.setattr(pd.httpx, "post", lambda *a, **k: called.append(1))
    body = client.post("/api/process-data/backfill-send", json={"dry_run": True}).json()
    assert body["ok"] is True and body["dry_run"] is True
    assert body["pack"]["projects"] == 1 and body["pack"]["skipped_rejected"] == 0
    assert called == []                             # 预览不下发


def test_backfill_send_dry_run_all_rejected_still_refuses(client, monkeypatch):
    """#75 C2：预览=真实判定——全否决账本 dry_run 同样回拒因，不为预览绕门。"""
    import app.routers.process_data as pd
    _seed_delivery(client, monkeypatch)
    for tgt, code in (("project", "P-D1"), ("topic", "cert")):
        assert client.post("/api/process-data/decisions", json={
            "target_type": tgt, "target_code": code,
            "timeline_day": "2026-12-14", "decision": "reject"}).status_code == 200
    called = []
    monkeypatch.setattr(pd.httpx, "post", lambda *a, **k: called.append(1))
    body = client.post("/api/process-data/backfill-send", json={"dry_run": True}).json()
    assert body["ok"] is False and "被否决" in body["error"]
    assert called == []


def test_backfill_send_migration_error_surfaces(client, monkeypatch):
    """#75 C3（round-5 #3）：无端点 + 迁移受阻 → 400 detail = 病根原文（sync_send 同形），
    不把「迁移受阻」误诊成「没建过标识」。"""
    import app.routers.process_data as pd
    monkeypatch.setattr(pd, "ensure_migrated",
                        lambda db: "旧单行配置迁移受阻：多实例数据待人工拆分（示例病根）")
    r = client.post("/api/process-data/backfill-send", json={})
    assert r.status_code == 400 and "迁移受阻" in r.json()["detail"]


def test_backfill_send_rejected_pack_shows_failure(client, monkeypatch):
    """#74 业务门 R8（同 sync_send 口径）：本机拒收（200+accepted=False，如空包/身份不符）
    → 对外呈失败带可读原因，不绿灯。"""
    import app.routers.process_data as pd
    _seed_delivery(client, monkeypatch)

    class _Post:
        status_code = 200
        def json(self):
            return {"accepted": False, "code": "E2003", "reason": "回填包 projects 与 topics 皆空"}

    monkeypatch.setattr(pd.httpx, "post", lambda url, json=None, timeout=None, **_kw: _Post())
    body = client.post("/api/process-data/backfill-send", json={}).json()
    assert body["ok"] is False
    assert "E2003" in body["error"] or "皆空" in body["error"]
    assert body["receipt"]["accepted"] is False


def test_backfill_send_non_admin_403(client, db_session):
    """#74 权限门：回填下发同汇聚面仅 admin（用户 2026-12-11「相关功能权限仅admin」）——
    非 admin 在取数前即 403（不会向本机发出任何下发）。与 test_process_data_admin_only 同形态。"""
    from app.core.security import hash_password
    from app.models import User
    db_session.add(User(username="tviewer74", name="观察者74", role="viewer",
                        password_hash=hash_password("testpass"), must_change_password=False))
    db_session.commit()
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "tviewer74", "password": "testpass"})
    assert client.post("/api/process-data/backfill-send", json={}).status_code == 403
