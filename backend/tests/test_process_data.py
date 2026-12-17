"""项目过程数据汇聚面定向回归层（P2/P3 → #68/#71/#73/#74/#75，按批专节追加）。

覆盖层：三份清单 CSV 导出与包契约（协议 §三）、专题主数据 CRUD、决策/否决与出清（#68）、
跨批合并层与增量门/同步即运算（#72/#73）、数据回填组包与业务门/预检（#74/#75）。
各节验收判据见对应批档 §2/§5；本档头不钉计数与行号（round-5 #8）。
"""
from __future__ import annotations

import csv
import io

# 协议 §三 包契约表头（与 routers/process_data.py 同源逐字）
HEAD_PROJECTS = "project_no,category,name,owner,market,plan_start,plan_end,platform_status,stage_no"
HEAD_TOPICS = "topic_code,显示名,判据描述,主题词,排除词,发件人,是否启用"

# 批 #73 T1：本机同步链现在串联「重建主数据 → 裁定 → 增量重算」，一段回执必带 compute 读数。
# done = 重算完成（平台据此才拉交付）；夹具统一注入本值，非 done 三态另有专节用例钉。
COMPUTE_DONE = {"status": "done",
                "reads": {"new_mails": 0, "stock_mids": 0, "threads": 0,
                          "threadless": 0, "watermarks": "unchanged"}}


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
            return {"batch_id": "b", "accepted": True, "added": 0, "updated": 0, "deleted": 0,
                    "compute": COMPUTE_DONE}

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
            return {"batch_id": "b", "accepted": True, "added": 0, "updated": 0, "deleted": 0,
                    "compute": COMPUTE_DONE}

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
