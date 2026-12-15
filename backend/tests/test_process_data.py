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

    monkeypatch.setattr(pd.httpx, "post", lambda url, content=None, headers=None, timeout=None: _Post())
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

    monkeypatch.setattr(pd.httpx, "post", lambda url, content=None, headers=None, timeout=None: _Post())
    monkeypatch.setattr(pd.httpx, "get", _boom)
    body = client.post("/api/process-data/sync-send", json={}).json()
    assert body["ok"] is True          # 一段回执已 accepted，不因交付拉取失败翻车
    assert body["delivery"] is None
    assert "无法连接" in body["delivery_error"]
    assert client.get("/api/process-data/projects").json()["projects"] == []
