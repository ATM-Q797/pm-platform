"""多实例对接端点 + 数据同步发包 定向测试（P1.5 + P4-pre）。

覆盖：旧单行配置迁移 / 生成式 key 一次性明文 + 列表脱敏尾 4 位 / 重复标识 409 /
留空 key 不改 / 轮换 / 删除 / 按行握手测试（mock httpx）/ 发包 dry_run 计数 /
真实发包（mock httpx.post）回执透传 / 无端点 400。收口时按仓惯例全删，仅留读数。
"""
from __future__ import annotations

from app.models import SyncConfig, SyncEndpoint


def _seed_legacy(db_session):
    db_session.add(SyncConfig(
        id=1, system_host="127.0.0.1", system_port=8765,
        platform_id="pm-legacy", system_key="legacy-k",
    ))
    db_session.commit()


def test_migrate_legacy_single_row(client, db_session):
    _seed_legacy(db_session)
    rows = client.get("/api/sync-endpoints").json()
    assert len(rows) == 1
    assert rows[0]["platform_id"] == "pm-legacy"
    assert "迁移" in rows[0]["remark"]
    assert rows[0]["has_system_key"] is True


def test_create_generates_key_once_masked_in_list(client):
    r = client.post("/api/sync-endpoints", json={
        "platform_id": "pm-01", "system_host": "127.0.0.1", "system_port": 8765, "remark": "张三-国内邮箱",
    })
    assert r.status_code == 201
    body = r.json()
    assert body["system_key"].startswith("sk-")  # 平台生成（口径①）
    full_key = body["system_key"]
    rows = client.get("/api/sync-endpoints").json()
    row = next(x for x in rows if x["platform_id"] == "pm-01")
    assert row["key_tail"] == "…" + full_key[-4:]  # 列表只显尾 4 位
    assert full_key not in str(rows)  # 明文永不出现在列表


def test_duplicate_platform_id_rejected(client):
    client.post("/api/sync-endpoints", json={"platform_id": "pm-dup", "system_host": "127.0.0.1", "system_port": 8765})
    r = client.post("/api/sync-endpoints", json={"platform_id": "pm-dup", "system_host": "127.0.0.1", "system_port": 8765})
    assert r.status_code == 409


def test_update_blank_key_keeps_old(client, db_session):
    r = client.post("/api/sync-endpoints", json={"platform_id": "pm-02", "system_host": "127.0.0.1", "system_port": 8765})
    eid = r.json()["id"]
    old_tail = r.json()["system_key"][-4:]
    client.put(f"/api/sync-endpoints/{eid}", json={"system_host": "10.0.0.2", "system_port": 9000, "remark": "改地址", "enabled": True})
    row = client.get("/api/sync-endpoints").json()
    updated = next(x for x in row if x["id"] == eid)
    assert updated["system_host"] == "10.0.0.2"
    assert updated["key_tail"] == "…" + old_tail  # 留空不改


def test_rotate_key_returns_new_once(client):
    r = client.post("/api/sync-endpoints", json={"platform_id": "pm-03", "system_host": "127.0.0.1", "system_port": 8765})
    eid, old_key = r.json()["id"], r.json()["system_key"]
    r2 = client.post(f"/api/sync-endpoints/{eid}/rotate-key")
    assert r2.status_code == 200
    assert r2.json()["system_key"] != old_key
    assert r2.json()["rotated"] is True


def test_delete_endpoint(client):
    r = client.post("/api/sync-endpoints", json={"platform_id": "pm-04", "system_host": "127.0.0.1", "system_port": 8765})
    eid = r.json()["id"]
    assert client.delete(f"/api/sync-endpoints/{eid}").status_code == 200
    assert all(x["id"] != eid for x in client.get("/api/sync-endpoints").json())


def test_handshake_per_row_records_last(client, monkeypatch):
    import app.services.sync_probe as probe
    r = client.post("/api/sync-endpoints", json={"platform_id": "pm-05", "system_host": "127.0.0.1", "system_port": 8765})
    eid = r.json()["id"]

    class _Resp:
        status_code = 200
        def json(self):
            return {"status": "alive", "protocol_version": "1.0"}

    class _Resp2:
        status_code = 200
        def json(self):
            return {"status": "ok", "pool_version": "a" * 64, "watermarks": []}

    monkeypatch.setattr(probe.httpx, "get", lambda url, timeout=None: _Resp())
    monkeypatch.setattr(probe.httpx, "post", lambda url, json=None, timeout=None: _Resp2())
    res = client.post(f"/api/sync-endpoints/{eid}/test-handshake").json()
    assert res["ok"] is True
    row = next(x for x in client.get("/api/sync-endpoints").json() if x["id"] == eid)
    assert row["last_handshake_ok"] is True and row["last_handshake_at"] is not None


def test_sync_send_requires_endpoint(client):
    r = client.post("/api/process-data/sync-send", json={})
    assert r.status_code == 400  # 无可用对接实例


def test_sync_send_dry_run_counts(client, db_session):
    from app.models import Project
    db_session.add(Project(code="P1", category="新需求", name="测试项目", owner="张三",
                           market="国内", status="进行中"))
    db_session.commit()
    client.post("/api/sync-endpoints", json={"platform_id": "pm-s1", "system_host": "127.0.0.1", "system_port": 8765})
    r = client.post("/api/process-data/sync-send", json={"dry_run": True})
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True and body["dry_run"] is True
    assert body["receipt"]["row_counts"]["project"] >= 1  # 项目行 + 阶段行合计
    assert body["batch_id"] != ""


def test_sync_send_real_receipt_passthrough(client, monkeypatch):
    import app.routers.process_data as pd
    client.post("/api/sync-endpoints", json={"platform_id": "pm-s2", "system_host": "127.0.0.1", "system_port": 8765})

    class _Resp:
        status_code = 200
        def json(self):
            # 批 #73 T1：本机同步链现在带 compute 读数（done = 已按新清单重算，平台才拉交付）
            return {"batch_id": "20261214-220000", "accepted": True, "added": 3, "updated": 1,
                    "deleted": 0, "warning": "", "reason": "",
                    "compute": {"status": "done", "reads": {"threads": 0, "new_mails": 0}}}

    captured = {}

    def _fake_post(url, content=None, headers=None, timeout=None):
        captured["url"] = url
        captured["body"] = content
        return _Resp()

    class _DelivResp:
        status_code = 200
        def json(self):
            return {"ok": True, "batch_id": "20261214-220000", "delivered_at": "",
                    "projects": [], "topics": [], "reference": []}

    monkeypatch.setattr(pd.httpx, "post", _fake_post)
    monkeypatch.setattr(pd.httpx, "get", lambda url, params=None, timeout=None: _DelivResp())
    r = client.post("/api/process-data/sync-send", json={})
    body = r.json()
    assert body["ok"] is True
    assert body["receipt"]["added"] == 3  # 一段回执原样透传
    assert captured["url"].endswith("/api/platform/sync")
    assert "项目清单.csv".encode("utf-8") in captured["body"]  # 中文文件名原样进 multipart
    assert body["delivery"] == {"projects": 0, "project_timelines": 0, "topics": 0, "topic_timelines": 0}


def test_sync_send_rejected_pack_shows_failure(client, monkeypatch):
    """round-1 #1（业务门 R8）：收端 accepted=False 必须对外呈失败，不能绿灯「同步完成」。"""
    import app.routers.process_data as pd
    client.post("/api/sync-endpoints", json={"platform_id": "pm-rj", "system_host": "127.0.0.1", "system_port": 8765})

    class _Resp:
        status_code = 200
        def json(self):
            return {"batch_id": "20261214-230000-000001", "accepted": False, "code": "E2001",
                    "reason": "表头契约不符", "added": 0, "updated": 0, "deleted": 0}

    monkeypatch.setattr(pd.httpx, "post", lambda url, content=None, headers=None, timeout=None: _Resp())
    body = client.post("/api/process-data/sync-send", json={}).json()
    assert body["ok"] is False
    assert "E2001" in body["error"]  # 有 code 回显 code（原回归，勿删）
    assert body["receipt"]["accepted"] is False

    class _RespNoCode:
        status_code = 200
        def json(self):
            return {"batch_id": "20261214-230000-000002", "accepted": False, "reason": "怪拒",
                    "added": 0, "updated": 0, "deleted": 0}  # 无 code 字段

    monkeypatch.setattr(pd.httpx, "post", lambda url, content=None, headers=None, timeout=None: _RespNoCode())
    body = client.post("/api/process-data/sync-send", json={}).json()
    assert body["ok"] is False
    assert "code 未回显" in body["error"]  # 缺 code 不编造 E 码（round-5 #1 回归钉）
    assert "E1" not in body["error"] and "E2" not in body["error"] and "E3" not in body["error"]


def test_platform_id_control_chars_422_both_entries(client):
    """round-5 #2 回归钉：platform_id 含 CR/LF → 新端点 POST 与旧单行 PUT 两道 API 入口都 422
    （与 system_key 同类用例「两道入口都钉」对称，防 validator 被删后注入面无声重开）。"""
    r = client.post("/api/sync-endpoints", json={"platform_id": "bad\r\nid",
                                                 "system_host": "127.0.0.1", "system_port": 8765})
    assert r.status_code == 422
    r2 = client.put("/api/sync-config", json={"system_host": "127.0.0.1", "system_port": 8765,
                                              "platform_id": "bad\r\nid", "system_key": "k1"})
    assert r2.status_code == 422


def test_short_key_masked_fully(client, db_session):
    """round-5 #6 回归钉：短于 8 位的存量 key 回显全遮蔽（不整 key 落屏幕）。"""
    from app.models import SyncEndpoint as SE
    db_session.add(SE(platform_id="pm-short", system_key="k1",
                      system_host="127.0.0.1", system_port=8765, remark="", enabled=True))
    db_session.commit()
    rows = client.get("/api/sync-endpoints").json()
    row = next(x for x in rows if x["platform_id"] == "pm-short")
    assert row["key_tail"] == "…"  # 不含 "k1"
    assert "k1" not in str(rows)


def test_self_key_min_8_chars_422_both_entries(client):
    """round-6 #1 回归钉：自填 key 至少 8 位——新建 POST 与更新 PUT 两道入口都 422。"""
    r = client.post("/api/sync-endpoints", json={"platform_id": "pm-k8", "system_host": "127.0.0.1",
                                                 "system_port": 8765, "system_key": "abc123"})
    assert r.status_code == 422
    eid = client.post("/api/sync-endpoints", json={"platform_id": "pm-k8b", "system_host": "127.0.0.1",
                                                   "system_port": 8765}).json()["id"]
    r2 = client.put(f"/api/sync-endpoints/{eid}", json={"system_host": "127.0.0.1", "system_port": 8765,
                                                         "system_key": "abc123"})
    assert r2.status_code == 422


def test_migration_blocks_bad_host_too(client, db_session):
    """round-6 #1 回归钉：迁移第三闸 system_host——带 URL 前缀的存量 host 挡在迁移口（两面 400，不入库）。"""
    from app.models import SyncEndpoint as SE
    db_session.add(SyncConfig(id=1, system_host="http://x", system_port=8765,
                              platform_id="pm-badhost", system_key="legacy-k"))
    db_session.commit()
    r = client.get("/api/sync-endpoints")
    assert r.status_code == 400
    assert "迁移受阻" in r.json()["detail"]
    r2 = client.post("/api/process-data/sync-send", json={})
    assert r2.status_code == 400
    assert "迁移受阻" in r2.json()["detail"]
    assert db_session.query(SE).count() == 0


def test_sync_send_all_disabled_says_disabled_not_never_built(client):
    """round-6 #4 回归钉：全部端点停用 + 缺省发包 → 文案「全部对接实例已停用」，不误报「没建过标识」。"""
    eid = client.post("/api/sync-endpoints", json={"platform_id": "pm-off3", "system_host": "127.0.0.1",
                                                    "system_port": 8765}).json()["id"]
    client.put(f"/api/sync-endpoints/{eid}", json={"system_host": "127.0.0.1", "system_port": 8765,
                                                    "enabled": False})
    r = client.post("/api/process-data/sync-send", json={})
    assert r.status_code == 400
    assert "全部对接实例已停用" in r.json()["detail"]


def test_batch_id_microsecond_no_collision(client):
    """round-1 #2：同秒两发 batch_id 不同（微秒段）——不撞收端幂等回放吞第二包。"""
    client.post("/api/sync-endpoints", json={"platform_id": "pm-b2", "system_host": "127.0.0.1", "system_port": 8765})
    b1 = client.post("/api/process-data/sync-send", json={"dry_run": True}).json()["batch_id"]
    b2 = client.post("/api/process-data/sync-send", json={"dry_run": True}).json()["batch_id"]
    assert b1 != b2


def test_sync_send_direct_migrates_legacy(client, db_session):
    """round-1 #3：旧单行配置 + 直连发包（不先访问列表）→ 自动迁移后可发。"""
    _seed_legacy(db_session)
    body = client.post("/api/process-data/sync-send", json={"dry_run": True}).json()
    assert body["ok"] is True
    assert body["endpoint"] == "pm-legacy"


def test_sync_send_specified_endpoint_missing_404(client):
    """round-2 #3 拆例①：指定 id 查无 → 404（与「无启用实例」400 分支不混）。"""
    r = client.post("/api/process-data/sync-send", json={"endpoint_id": 99999})
    assert r.status_code == 404
    assert "指定端点不存在" in r.json()["detail"]


def test_sync_send_disabled_endpoint_400(client):
    """round-2 #3 拆例②：指定已停用端点 → 400（独立信号，不被 404 遮蔽）。"""
    r = client.post("/api/sync-endpoints", json={"platform_id": "pm-off", "system_host": "127.0.0.1", "system_port": 8765})
    eid = r.json()["id"]
    client.put(f"/api/sync-endpoints/{eid}", json={"system_host": "127.0.0.1", "system_port": 8765,
                                                    "remark": "", "enabled": False})
    r = client.post("/api/process-data/sync-send", json={"endpoint_id": eid})
    assert r.status_code == 400
    assert "停用" in r.json()["detail"]


def test_system_key_rejects_control_chars_422(client):
    """round-2 #3 拆例③ + round-3 #5 回归：含 CR/LF 的 key 进 multipart 会破坏分片结构——两道入口都拒。"""
    bad = client.post("/api/sync-endpoints", json={"platform_id": "pm-cr", "system_host": "127.0.0.1",
                                                   "system_port": 8765, "system_key": "bad\r\nkey"})
    assert bad.status_code == 422
    old_face = client.put("/api/sync-config", json={"system_host": "127.0.0.1", "system_port": 8765,
                                                    "platform_id": "pm-oldface", "system_key": "bad\nkey"})
    assert old_face.status_code == 422  # 旧单行入口同尺（round-2 #1 修复的回归钉）


def test_migration_blocked_reason_surfaced(client, db_session):
    """round-3 #5 + round-4 #2：旧单行 key 违规 → 迁移受阻，病根在列表面与发包面双上浮；
    坏 key 不入库（两件都验，不以「列表空」冒充合格）。"""
    from app.models import SyncEndpoint as SE
    db_session.add(SyncConfig(id=1, system_host="127.0.0.1", system_port=8765,
                              platform_id="pm-badlegacy", system_key="bad\r\nkey"))
    db_session.commit()
    r = client.post("/api/process-data/sync-send", json={})
    assert r.status_code == 400
    assert "迁移受阻" in r.json()["detail"]  # 发包面病根可见
    r2 = client.get("/api/sync-endpoints")
    assert r2.status_code == 400  # 列表面同上浮（round-4 #2），不再静默回空表
    assert "迁移受阻" in r2.json()["detail"]
    assert db_session.query(SE).count() == 0  # 坏 key 不入库


def test_migration_blocks_bad_platform_id_too(client, db_session):
    """round-4 #1 回归钉：platform_id 兄弟字段同过值域闸——含 CR/LF 的存量 id 一样挡在迁移口。"""
    from app.models import SyncEndpoint as SE
    db_session.add(SyncConfig(id=1, system_host="127.0.0.1", system_port=8765,
                              platform_id="bad\r\nid", system_key="k1"))
    db_session.commit()
    r = client.get("/api/sync-endpoints")
    assert r.status_code == 400
    assert "迁移受阻" in r.json()["detail"]
    assert db_session.query(SE).count() == 0


def test_header_contract_pinned(client, db_session):
    """契约钉版（round-1 #8）：锁的是「包能否过收端契约闸」的行为——组包产物表头与协议 §三
    列序一致（收端按此 E2001 闸校验），漂移即红；不锁排版文本。"""
    from app.routers.process_data import _projects_csv_text, _topics_csv_text
    proj, _ = _projects_csv_text(db_session)
    top, _ = _topics_csv_text(db_session)
    assert proj.splitlines()[0].split(",") == ["project_no", "category", "name", "owner", "market",
                                               "plan_start", "plan_end", "platform_status", "stage_no"]
    assert top.splitlines()[0].split(",") == ["topic_code", "显示名", "判据描述", "主题词", "排除词", "发件人", "是否启用"]
