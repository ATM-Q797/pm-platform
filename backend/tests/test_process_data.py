"""P2 项目清单/专题清单 CSV 导出 + P3 专题主数据定向测试（握手打通与P2P3 批）。

验收对照（批档 §2）：①9 列列序与协议 §三逐字一致、BOM、阶段行 stage_no=phase_type；
②7 列专题导出、「｜」分隔原样落列；③topic_code 重复 → 409；④字段校验 422；⑤非 admin 403。
"""
from __future__ import annotations

import csv
import io

# 协议 §三 包契约表头（与 routers/process_data.py 同源逐字）
HEAD_PROJECTS = "project_no,category,name,owner,market,plan_start,plan_end,platform_status,stage_no"
HEAD_TOPICS = "topic_code,显示名,判据描述,主题词,排除词,发件人,是否启用"


def _make_project(db_session, code="P-2026-001", name="智能终端研发", n_phases=2):
    from app.models import Phase, Project
    p = Project(code=code, name=name, category="新需求", owner="张三", market="国内",
                status="进行中", plan_start=None, plan_end=None)
    db_session.add(p)
    db_session.flush()
    for i in range(n_phases):
        db_session.add(Phase(project_id=p.id, phase_type=f"P{i + 1}", name=f"阶段{i + 1}",
                             sequence=i + 1, status="未开始", progress=0))
    db_session.commit()
    return p


def _make_topic(db_session, code="topic_a", name="专题A"):
    from app.models import TopicMaster
    t = TopicMaster(topic_code=code, display_name=name, criteria_desc="含批次关键词的邮件",
                    keywords="批次｜投料", exclude_words="废料", senders="王俊厶｜魏锦花", enabled=True)
    db_session.add(t)
    db_session.commit()
    return t


# ── P2 项目清单导出 ──

def test_export_projects_header_9cols(client):
    resp = client.get("/api/process-data/export/projects")
    assert resp.status_code == 200
    assert resp.content.startswith(b"\xef\xbb\xbf")  # BOM 必须在（无 BOM 会红——utf-8-sig 解码不能验 BOM）
    text = resp.content.decode("utf-8-sig")
    head = text.splitlines()[0]
    assert head == HEAD_PROJECTS


def test_export_projects_rows_project_and_phase(client, db_session):
    _make_project(db_session)
    resp = client.get("/api/process-data/export/projects")
    rows = list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))
    assert rows[0] == HEAD_PROJECTS.split(",")
    proj_row, ph1, ph2 = rows[1], rows[2], rows[3]
    assert proj_row[0] == "P-2026-001" and proj_row[2] == "智能终端研发" and proj_row[8] == ""  # 项目行 stage_no 空
    assert ph1[8] == "P1" and ph1[2] == "阶段1"  # 阶段行 stage_no=phase_type、name=阶段名
    assert ph2[8] == "P2"
    assert len(rows) == 4  # 表头 + 1 项目行 + 2 阶段行


def test_export_projects_rfc4180_roundtrip(client, db_session):
    from app.models import Project
    db_session.add(Project(code="P,X\"2", name="带,逗号\"引号\n换行", category="定制",
                           owner="李四", market="海外", status="进行中"))
    db_session.commit()
    resp = client.get("/api/process-data/export/projects")
    rows = list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))
    hit = [r for r in rows if r[0] == 'P,X"2']
    assert len(hit) == 1
    assert hit[0][2] == '带,逗号"引号\n换行'  # RFC 4180 round-trip 无损


def test_export_topics_header_and_values(client, db_session):
    _make_topic(db_session)
    resp = client.get("/api/process-data/export/topics")
    assert resp.content.startswith(b"\xef\xbb\xbf")  # BOM 同款钉
    text = resp.content.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text)))
    assert rows[0] == HEAD_TOPICS.split(",")
    assert rows[1] == ["topic_a", "专题A", "含批次关键词的邮件", "批次｜投料", "废料", "王俊厶｜魏锦花", "是"]


# ── P3 专题主数据 ──

def test_topic_master_create_and_list(client):
    resp = client.post("/api/process-data/topics/master", json={
        "topic_code": "cert", "display_name": "认证与合规", "criteria_desc": "认证测试进度类邮件"})
    assert resp.status_code == 201
    body = resp.json()
    assert body["topic_code"] == "cert" and body["enabled"] is True
    lst = client.get("/api/process-data/topics/master").json()
    assert len(lst) == 1 and lst[0]["display_name"] == "认证与合规"


def test_topic_master_duplicate_code_409(client, db_session):
    _make_topic(db_session)
    resp = client.post("/api/process-data/topics/master", json={
        "topic_code": "topic_a", "display_name": "另一个", "criteria_desc": "x"})
    assert resp.status_code == 409
    assert "重复" in resp.json()["detail"]


def test_topic_master_validation_422(client):
    for payload in (
        {"topic_code": "a b", "display_name": "x", "criteria_desc": "y"},          # 空白
        {"topic_code": "a｜b", "display_name": "x", "criteria_desc": "y"},          # 分隔符
        {"topic_code": "", "display_name": "x", "criteria_desc": "y"},              # 空码
        {"topic_code": "ok", "display_name": "", "criteria_desc": "y"},             # 空显示名
        {"topic_code": "ok", "display_name": "x", "criteria_desc": ""},             # 空判据
    ):
        assert client.post("/api/process-data/topics/master", json=payload).status_code == 422


def test_process_data_admin_only(client, db_session):
    from app.core.security import hash_password
    from app.models import User
    db_session.add(User(username="tviewer2", name="观察者2", role="viewer",
                        password_hash=hash_password("testpass"), must_change_password=False))
    db_session.commit()
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "tviewer2", "password": "testpass"})
    assert client.get("/api/process-data/export/projects").status_code == 403
    assert client.get("/api/process-data/export/topics").status_code == 403
    assert client.get("/api/process-data/topics/master").status_code == 403
    assert client.post("/api/process-data/topics/master", json={
        "topic_code": "x", "display_name": "x", "criteria_desc": "y"}).status_code == 403
    assert client.get("/api/process-data/projects").status_code == 403
    assert client.get("/api/process-data/topics").status_code == 403
    assert client.get("/api/process-data/archive").status_code == 403
    assert client.get("/api/process-data/export/decisions").status_code == 403
    assert client.post("/api/process-data/decisions", json={
        "target_type": "project", "target_code": "x",
        "timeline_day": "2026-12-14", "decision": "confirm"}).status_code == 403


# ── P4 接入：S4 交付拉取落表 + 待审卡片接口 ──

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


def test_delivery_cards_empty_without_batch(client):
    body = client.get("/api/process-data/projects").json()
    assert body == {"batch_id": "", "delivered_at": "", "projects": []}
    body = client.get("/api/process-data/topics").json()
    assert body == {"batch_id": "", "delivered_at": "", "topics": []}


def test_sync_send_stores_delivery_and_lights_cards(client, monkeypatch):
    import app.routers.process_data as pd
    client.post("/api/sync-endpoints", json={
        "platform_id": "pm-del1", "system_host": "127.0.0.1", "system_port": 8765})

    class _Post:
        status_code = 200
        def json(self):
            return {"batch_id": "b", "accepted": True, "added": 0, "updated": 0, "deleted": 0}

    class _Get:
        status_code = 200
        def json(self):
            return _delivery_payload()

    monkeypatch.setattr(pd.httpx, "post", lambda url, content=None, headers=None, timeout=None, **_kw: _Post())
    monkeypatch.setattr(pd.httpx, "get", lambda url, params=None, timeout=None: _Get())
    body = client.post("/api/process-data/sync-send", json={}).json()
    assert body["ok"] is True
    assert body["delivery"] == {"projects": 1, "project_timelines": 1, "topics": 1, "topic_timelines": 1}
    assert body["delivery_error"] is None

    pj = client.get("/api/process-data/projects").json()
    assert pj["batch_id"] == body["batch_id"]
    assert len(pj["projects"]) == 1
    p = pj["projects"][0]
    assert p["project_no"] == "P-D1" and p["current_stage"] == "样机打样"
    assert p["timelines"][0]["message_ids"] == ["m1", "m2"]

    tp = client.get("/api/process-data/topics").json()
    assert len(tp["topics"]) == 1
    assert tp["topics"][0]["topic_code"] == "cert"
    assert tp["topics"][0]["timelines"][0]["message_ids"] == ["m1"]


def test_delivery_fetch_failure_keeps_ok_with_delivery_error(client, monkeypatch):
    import httpx
    import app.routers.process_data as pd
    client.post("/api/sync-endpoints", json={
        "platform_id": "pm-del2", "system_host": "127.0.0.1", "system_port": 8765})

    class _Post:
        status_code = 200
        def json(self):
            return {"batch_id": "b", "accepted": True, "added": 0, "updated": 0, "deleted": 0}

    def _boom(url, params=None, timeout=None):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(pd.httpx, "post", lambda url, content=None, headers=None, timeout=None, **_kw: _Post())
    monkeypatch.setattr(pd.httpx, "get", _boom)
    body = client.post("/api/process-data/sync-send", json={}).json()
    assert body["ok"] is True          # 一段回执已 accepted，不因交付拉取失败翻车
    assert body["delivery"] is None
    assert "无法连接" in body["delivery_error"]
    assert client.get("/api/process-data/projects").json()["projects"] == []


# ── P5 日级决策 + 决策库 + 决策回推.csv ──

HEAD_DECISIONS = "message_id,item_type,target,decision,decided_at,decided_by,备注"


def _seed_delivery(client, monkeypatch, payload=None):
    """同步一次交付数据（mock 本机接口）；返回 (sync_send 回执, 捕获的 multipart body)。"""
    import app.routers.process_data as pd
    client.post("/api/sync-endpoints", json={
        "platform_id": "pm-p5", "system_host": "127.0.0.1", "system_port": 8765})

    class _Post:
        status_code = 200
        def json(self):
            return {"batch_id": "b", "accepted": True, "added": 0, "updated": 0, "deleted": 0}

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


def test_decision_confirm_flows_to_archive_and_card_disappears(client, monkeypatch):
    """确认（项目行）：/projects 卡消失；/archive 只含已确认日（带确认人/时间）。"""
    _seed_delivery(client, monkeypatch)
    assert len(client.get("/api/process-data/projects").json()["projects"]) == 1
    r = client.post("/api/process-data/decisions", json={
        "target_type": "project", "target_code": "P-D1",
        "timeline_day": "2026-12-14", "decision": "confirm"})
    assert r.status_code == 200
    assert r.json()["decided_by"] == "测试管理员"
    assert client.get("/api/process-data/projects").json()["projects"] == []  # 全部日决策完 → 卡消失
    arch = client.get("/api/process-data/archive").json()
    assert len(arch["projects"]) == 1
    p = arch["projects"][0]
    assert p["project_no"] == "P-D1" and p["confirmed_by"] == "测试管理员"
    assert p["timelines"][0]["decision"] == "confirm"
    # 已决策日再裁 → 409（决策库只读，无改判）
    r2 = client.post("/api/process-data/decisions", json={
        "target_type": "project", "target_code": "P-D1",
        "timeline_day": "2026-12-14", "decision": "reject"})
    assert r2.status_code == 409


def test_decision_topic_scope_auto_only(client, monkeypatch):
    """专题行限 auto 日可裁：final 日裁 → 400；终态卡无待审日即退场（用户 2026-12-16 ③裁定）；
    auto 日否决 → 卡消失且不入库。"""
    payload = _delivery_payload()
    payload["topics"][0]["confirm_status"] = "final"
    _seed_delivery(client, monkeypatch, payload)
    # 终态卡无待审日 → 从汇聚页消失（用户 2026-12-16 ③「审核中内容是我已经确认过的，
    # 按规则不应该显示在这」——已确认内容在决策库展示，不挂审核中）
    tp = client.get("/api/process-data/topics").json()["topics"]
    assert tp == []
    r = client.post("/api/process-data/decisions", json={
        "target_type": "topic", "target_code": "cert",
        "timeline_day": "2026-12-14", "decision": "confirm"})
    assert r.status_code == 400 and "auto" in r.json()["detail"]

    # auto 专题：否决 → 卡消失、不入决策库
    _seed_delivery(client, monkeypatch)
    r2 = client.post("/api/process-data/decisions", json={
        "target_type": "topic", "target_code": "cert",
        "timeline_day": "2026-12-14", "decision": "reject"})
    assert r2.status_code == 200
    assert client.get("/api/process-data/topics").json()["topics"] == []
    assert client.get("/api/process-data/archive").json()["topics"] == []


def test_decision_project_reject_clears_card_without_archive(client, monkeypatch):
    """项目行否决：该日清除、卡消失（全部日决策完）、不入决策库。"""
    _seed_delivery(client, monkeypatch)
    r = client.post("/api/process-data/decisions", json={
        "target_type": "project", "target_code": "P-D1",
        "timeline_day": "2026-12-14", "decision": "reject"})
    assert r.status_code == 200
    assert client.get("/api/process-data/projects").json()["projects"] == []
    assert client.get("/api/process-data/archive").json()["projects"] == []


def test_decision_no_batch_and_missing_day(client, monkeypatch):
    r = client.post("/api/process-data/decisions", json={
        "target_type": "project", "target_code": "P-D1",
        "timeline_day": "2026-12-14", "decision": "confirm"})
    assert r.status_code == 400  # 无交付数据
    assert client.get("/api/process-data/archive").json() == {
        "batch_id": "", "projects": [], "topics": []}
    _seed_delivery(client, monkeypatch)
    r2 = client.post("/api/process-data/decisions", json={
        "target_type": "project", "target_code": "P-D1",
        "timeline_day": "2099-01-01", "decision": "confirm"})
    assert r2.status_code == 404  # 缺日


def test_decision_empty_message_ids_rejected(client, monkeypatch):
    """该日无 message_id 可回推 → 400（不记账本、不产生永不下发却置 pushed 的账）。"""
    payload = _delivery_payload()
    payload["projects"][0]["timelines"][0]["message_ids"] = []
    _seed_delivery(client, monkeypatch, payload)
    r = client.post("/api/process-data/decisions", json={
        "target_type": "project", "target_code": "P-D1",
        "timeline_day": "2026-12-14", "decision": "confirm"})
    assert r.status_code == 400 and "message_id" in r.json()["detail"]


def test_topic_rejected_day_reappears_with_new_message_ids(client, monkeypatch, db_session):
    """topic 否决 + 新批同日出现全新 message_ids → 不回填否决、回汇聚页待审，可再裁。"""
    _seed_delivery(client, monkeypatch)
    assert client.post("/api/process-data/decisions", json={
        "target_type": "topic", "target_code": "cert",
        "timeline_day": "2026-12-14", "decision": "reject"}).status_code == 200
    assert client.get("/api/process-data/topics").json()["topics"] == []

    payload = _delivery_payload()
    payload["topics"][0]["timelines"][0]["message_ids"] = ["m1", "m9"]  # 全新邮件 m9
    _seed_delivery(client, monkeypatch, payload)
    tp = client.get("/api/process-data/topics").json()["topics"]
    assert len(tp) == 1
    assert tp[0]["timelines"][0]["decision"] is None  # 未回填否决 → 待审
    # 可再裁（账本键同 → upsert，message_ids 换成新批的）
    r2 = client.post("/api/process-data/decisions", json={
        "target_type": "topic", "target_code": "cert",
        "timeline_day": "2026-12-14", "decision": "confirm"})
    assert r2.status_code == 200
    from app.models import AggregationDecision
    row = db_session.query(AggregationDecision).filter_by(
        target_type="topic", target_code="cert", timeline_day="2026-12-14").one()
    assert row.decision == "confirm" and "m9" in row.message_ids


def test_decisions_csv_generated_and_marked_pushed(client, monkeypatch, db_session):
    """决策回推.csv：message_ids 展开 × adopt/reject，row_counts.decision 相等；accepted 后置 pushed。"""
    _seed_delivery(client, monkeypatch)
    client.post("/api/process-data/decisions", json={
        "target_type": "project", "target_code": "P-D1",
        "timeline_day": "2026-12-14", "decision": "confirm"})
    client.post("/api/process-data/decisions", json={
        "target_type": "topic", "target_code": "cert",
        "timeline_day": "2026-12-14", "decision": "reject"})

    # 推送前预览口：pending 账本展开 3 行（项目 2 封 adopt + 专题 1 封 reject）
    resp = client.get("/api/process-data/export/decisions")
    assert resp.status_code == 200
    assert resp.content.startswith(b"\xef\xbb\xbf")
    text = resp.content.decode("utf-8-sig")
    assert text.splitlines()[0] == HEAD_DECISIONS
    assert "m1,project_link,P-D1,adopt" in text
    assert "m2,project_link,P-D1,adopt" in text
    assert "m1,topic,cert,reject" in text
    assert len(text.strip().splitlines()) == 1 + 3

    body2, captured = _seed_delivery(client, monkeypatch)
    raw = captured["body"].decode("utf-8", "ignore")
    assert "决策回推.csv" in raw and '"decision": 3' in raw  # row_counts.decision = 3
    assert "m1,project_link,P-D1,adopt" in raw
    assert "m1,topic,cert,reject" in raw

    from app.models import AggregationDecision
    rows = db_session.query(AggregationDecision).all()
    assert len(rows) == 2
    assert all(x.push_status == "pushed" for x in rows)
    assert all(x.pushed_batch_id == body2["batch_id"] for x in rows)

    # pushed 后再打包：决策回推.csv 回到只有表头（row_counts.decision=0）
    _b3, cap3 = _seed_delivery(client, monkeypatch)
    assert '"decision": 0' in cap3["body"].decode("utf-8", "ignore")
    assert client.get("/api/process-data/export/decisions").content.decode("utf-8-sig").strip() == HEAD_DECISIONS


def test_decision_backfilled_on_new_batch(client, monkeypatch):
    """跨批合并：新批落表后按账本回填——已确认日直接落决策库，不回汇聚页。"""
    _seed_delivery(client, monkeypatch)
    client.post("/api/process-data/decisions", json={
        "target_type": "project", "target_code": "P-D1",
        "timeline_day": "2026-12-14", "decision": "confirm"})
    body2, _ = _seed_delivery(client, monkeypatch)
    arch = client.get("/api/process-data/archive").json()
    assert arch["batch_id"] == body2["batch_id"]
    assert arch["projects"][0]["timelines"][0]["decision"] == "confirm"
    assert client.get("/api/process-data/projects").json()["projects"] == []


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
                    "source_fingerprint": state["fp"]}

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
