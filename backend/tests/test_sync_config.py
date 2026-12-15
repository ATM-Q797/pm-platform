"""P1 数据同步配置 API 定向测试（平台对接 P1 配置登记批）。

验收对照（批档 §2）：
1. GET/PUT /api/sync-config 权限 403 矩阵（非 admin）
2. system_key 回显脱敏、留空不改（业务门：不静默清空凭据）
3. POST /api/sync-config/test 对 mock /ping 返回 protocol_version；连不上给可读原因
4. 前端表单验证见批档 §5，不在本文件
"""
from __future__ import annotations

import app.routers.sync_config as sync_config_router
import httpx


class _FakePingResp:
    status_code = 200

    def json(self):
        # 协议 H1 真实形状（docs/平台对接协议.md §二）：status 值是 "alive" 不是 "ok"
        return {"status": "alive", "protocol_version": "1.0"}


class _LegacyOkResp:
    status_code = 200

    def json(self):
        return {"status": "ok", "protocol_version": "1.0"}


def _put_config(client, **overrides):
    payload = {
        "system_host": "127.0.0.1",
        "system_port": 8765,
        "platform_id": "pm-01",
        "system_key": "secret-key-123",
    }
    payload.update(overrides)
    return client.put("/api/sync-config", json=payload)


def test_get_config_initial_state(client):
    resp = client.get("/api/sync-config")
    assert resp.status_code == 200
    body = resp.json()
    assert body["configured"] is False
    assert body["has_system_key"] is False
    assert body["protocol_version"] == "1.0"
    assert "system_key" not in body  # 永不回明文字段


def test_put_then_get_masks_key(client):
    resp = _put_config(client)
    assert resp.status_code == 200
    body = resp.json()
    assert body["configured"] is True
    assert body["has_system_key"] is True
    assert body["system_host"] == "127.0.0.1"
    assert "secret-key-123" not in resp.text  # 明文不得出现在回显
    get_text = client.get("/api/sync-config").text
    assert "secret-key-123" not in get_text
    assert client.get("/api/sync-config").json()["has_system_key"] is True


def test_put_blank_key_keeps_old(client, db_session):
    _put_config(client, system_key="old-key-456")
    resp = _put_config(client, system_host="h2", system_port=9000, platform_id="p2", system_key="")
    assert resp.status_code == 200
    assert resp.json()["has_system_key"] is True
    from app.models import SyncConfig
    row = db_session.get(SyncConfig, 1)
    db_session.refresh(row)
    assert row.system_key == "old-key-456"  # 留空 = 不改（不静默清空凭据）
    assert row.system_host == "h2"
    assert row.system_port == 9000


def test_put_strips_whitespace(client):
    _put_config(client, system_host="  host-a  ", platform_id=" pm-01 ", system_key=" k ")
    body = client.get("/api/sync-config").json()
    assert body["system_host"] == "host-a"
    assert body["platform_id"] == "pm-01"


def test_port_out_of_range_rejected(client):
    resp = _put_config(client, system_port=0)
    assert resp.status_code == 422
    resp = _put_config(client, system_port=70000)
    assert resp.status_code == 422


def test_host_rejects_scheme_and_whitespace(client):
    """评审 🟡#2：畸形主机名在入口拒（不靠异常兜底吃掉）。"""
    resp = _put_config(client, system_host="http://127.0.0.1")
    assert resp.status_code == 422
    resp = _put_config(client, system_host="127.0.0.1 8080")
    assert resp.status_code == 422
    resp = _put_config(client, system_host="")
    assert resp.status_code == 422


def test_test_connection_requires_host(client):
    resp = client.post("/api/sync-config/test")
    assert resp.status_code == 400  # 缺目标是请求错误，不是阴性结果
    assert "尚未配置" in resp.json()["detail"]


def test_test_connection_ok(client, monkeypatch):
    _put_config(client)
    monkeypatch.setattr(sync_config_router.httpx, "get", lambda url, timeout=None: _FakePingResp())
    resp = client.post("/api/sync-config/test")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True  # 协议形状 {"status":"alive"} 被接受
    assert body["protocol_version"] == "1.0"
    assert body["latency_ms"] is not None


def test_test_connection_accepts_protocol_alive(client, monkeypatch):
    """协议形状响应被接受：H1 契约值是 alive（评审 🔴#1 回归钉）。"""
    _put_config(client)
    monkeypatch.setattr(sync_config_router.httpx, "get", lambda url, timeout=None: _FakePingResp())
    assert client.post("/api/sync-config/test").json()["ok"] is True


def test_test_connection_compat_ok_also_accepted(client, monkeypatch):
    """联调期兼容值 ok 也接受（以协议值 alive 为准，不反向锁死）。"""
    _put_config(client)
    monkeypatch.setattr(sync_config_router.httpx, "get", lambda url, timeout=None: _LegacyOkResp())
    assert client.post("/api/sync-config/test").json()["ok"] is True


def test_test_connection_unreachable_gives_readable_reason(client, monkeypatch):
    _put_config(client)

    def _refused(url, timeout=None):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(sync_config_router.httpx, "get", _refused)
    resp = client.post("/api/sync-config/test")
    assert resp.status_code == 200  # 阴性结果是合法结果，不抛裸异常
    body = resp.json()
    assert body["ok"] is False
    assert "无法连接" in body["error"]


def test_non_admin_forbidden(client, db_session):
    """403 矩阵：viewer/manager/engineer 三类非 admin 均拒（机制同源 require_role(\"admin\")）。"""
    from app.core.security import hash_password
    from app.models import User
    for i, role in enumerate(("viewer", "manager", "engineer")):
        db_session.add(User(
            username=f"testuser{i}",
            name=f"测试{role}",
            role=role,
            password_hash=hash_password("testpass"),
            must_change_password=False,
        ))
    db_session.commit()
    for i, role in enumerate(("viewer", "manager", "engineer")):
        assert client.post("/api/auth/logout").status_code == 200
        assert client.post(
            "/api/auth/login", json={"username": f"testuser{i}", "password": "testpass"}
        ).status_code == 200
        assert client.get("/api/sync-config").status_code == 403, role
        assert _put_config(client).status_code == 403, role
        assert client.post("/api/sync-config/test").status_code == 403, role
        assert client.post("/api/sync-config/test/handshake").status_code == 403, role  # 握手测试同门（round1#4）


def test_host_rejects_url_path_and_port_chars(client):
    """评审补修#1：主机名含 URL 分隔符在入口拒——防直拼 URL 吞端口误导排障。"""
    for bad in ("192.168.1.100/extract", "192.168.1.100:9000", "host?a=1", "user@host", "host#x"):
        resp = _put_config(client, system_host=bad)
        assert resp.status_code == 422, bad


def test_test_connection_protocol_version_non_string_degrades(client, monkeypatch):
    """评审补修#2：/ping 回非字符串 protocol_version → 降级 None，不裸抛 500。"""
    class _WeirdResp:
        status_code = 200

        def json(self):
            return {"status": "alive", "protocol_version": {"nested": True}}

    _put_config(client)
    monkeypatch.setattr(sync_config_router.httpx, "get", lambda url, timeout=None: _WeirdResp())
    resp = client.post("/api/sync-config/test")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True  # alive=连通语义不变
    assert body["protocol_version"] is None  # 类型畸形降级为未知


def test_test_connection_legacy_bad_host_gives_readable_reason(client, db_session):
    """评审补修二轮#1：存量畸形 host（绕过入口校验直写库）拼 URL 前被同款校验拦下。"""
    from app.models import SyncConfig as SyncConfigRow
    db_session.add(SyncConfigRow(
        id=1, system_host="192.168.1.100/extract", system_port=8080,
        platform_id="p", system_key="k",
    ))
    db_session.commit()
    resp = client.post("/api/sync-config/test")
    assert resp.status_code == 200  # 阴性结果是合法结果，不裸抛
    body = resp.json()
    assert body["ok"] is False
    assert "不合法" in body["error"]  # 可读原因，且不打出吞端口的错误 URL


def test_test_connection_legacy_padded_host_uses_normalized_url(client, db_session, monkeypatch):
    """评审终轮#1：存量行包边空白 host 用规范化返回值拼 URL，不打带空格畸形 URL。"""
    from app.models import SyncConfig as SyncConfigRow
    db_session.add(SyncConfigRow(
        id=1, system_host=" 127.0.0.1 ", system_port=8080,
        platform_id="p", system_key="k",
    ))
    db_session.commit()
    seen: dict[str, str] = {}

    def _capture(url, timeout=None):
        seen["url"] = url
        return _FakePingResp()

    monkeypatch.setattr(sync_config_router.httpx, "get", _capture)
    resp = client.post("/api/sync-config/test")
    assert resp.status_code == 200
    assert resp.json()["ok"] is True  # 包边空白不误伤——规范化后正常探活
    assert seen["url"] == "http://127.0.0.1:8080/ping"  # 规范化值拼 URL


# ---------- 握手测试（H1→H2 两段链） ----------

class _FakeHandshakeResp:
    status_code = 200

    def json(self):
        return {"status": "ok", "pool_version": "a" * 64, "protocol_version": "1.0",
                "watermarks": [{"folder": "INBOX", "last_uid": 1, "last_sync_at": "t"}]}


class _HandshakeRejectResp:
    status_code = 401

    def json(self):
        return {"status": "rejected", "code": "E1001", "reason": "身份不符"}


def _cfg_with_creds(client):
    resp = _put_config(client, platform_id="pm-01", system_key="sk")
    assert resp.status_code == 200


def test_handshake_requires_config(client):
    resp = client.post("/api/sync-config/test/handshake")
    assert resp.status_code == 400
    assert "尚未配置" in resp.json()["detail"]


def test_handshake_requires_credentials(client, db_session):
    from app.models import SyncConfig as SyncConfigRow
    # 直插库行（PUT 层 min_length=1 拒空凭据——正好覆盖「存库层存在空凭据」的防御分支）
    db_session.add(SyncConfigRow(id=1, system_host="127.0.0.1", system_port=8080,
                                 platform_id="", system_key=""))
    db_session.commit()
    resp = client.post("/api/sync-config/test/handshake")
    assert resp.status_code == 400
    assert "platform_id" in resp.json()["detail"]


def test_handshake_full_chain_ok(client, monkeypatch):
    _cfg_with_creds(client)
    monkeypatch.setattr(sync_config_router.httpx, "get", lambda url, timeout=None: _FakePingResp())
    monkeypatch.setattr(sync_config_router.httpx, "post", lambda url, json=None, timeout=None: _FakeHandshakeResp())
    resp = client.post("/api/sync-config/test/handshake")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True and body["ping_ok"] is True and body["handshake_ok"] is True
    assert body["pool_version"] == "a" * 64
    assert len(body["watermarks"]) == 1


def test_handshake_ping_stage_fail(client, monkeypatch):
    _cfg_with_creds(client)

    def _refused(url, timeout=None):
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(sync_config_router.httpx, "get", _refused)
    resp = client.post("/api/sync-config/test/handshake")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is False and body["ping_ok"] is False
    assert body["handshake_ok"] is None  # H1 败则 H2 不发
    assert body["error_stage"] == "ping"


def test_handshake_h2_reject_carries_code(client, monkeypatch):
    _cfg_with_creds(client)
    monkeypatch.setattr(sync_config_router.httpx, "get", lambda url, timeout=None: _FakePingResp())
    monkeypatch.setattr(sync_config_router.httpx, "post", lambda url, json=None, timeout=None: _HandshakeRejectResp())
    resp = client.post("/api/sync-config/test/handshake")
    body = resp.json()
    assert body["ok"] is False and body["ping_ok"] is True and body["handshake_ok"] is False
    assert "E1001" in body["error"] and "身份不符" in body["error"]
    assert body["error_stage"] == "handshake"


def test_handshake_sends_ts_for_clock_tolerance(client, monkeypatch):
    """H2 载荷须带 ts（协议 §九 ±5min 时钟容忍）。"""
    import time as _time
    _cfg_with_creds(client)
    seen_payload: dict = {}

    def _capture_post(url, json=None, timeout=None):
        seen_payload.update(json or {})
        return _FakeHandshakeResp()

    monkeypatch.setattr(sync_config_router.httpx, "get", lambda url, timeout=None: _FakePingResp())
    monkeypatch.setattr(sync_config_router.httpx, "post", _capture_post)
    client.post("/api/sync-config/test/handshake")
    assert seen_payload.get("platform_id") == "pm-01"
    assert seen_payload.get("system_key") == "sk"
    assert abs(seen_payload.get("ts", 0) - _time.time()) < 60


# ---------- #44 回显规范化 / #43 upsert 并发 ----------

def test_get_config_normalizes_padded_host(client, db_session):
    """#44：存量行包边空白 host 回显走 test 同一把尺（validate_system_host 规范化）。"""
    from app.models import SyncConfig as SyncConfigRow
    db_session.add(SyncConfigRow(
        id=1, system_host=" 127.0.0.1 ", system_port=8080,
        platform_id="p", system_key="k",
    ))
    db_session.commit()
    body = client.get("/api/sync-config").json()
    assert body["system_host"] == "127.0.0.1"


def test_put_upsert_race_retries_as_update(client, db_session, monkeypatch):
    """#43：并发首存撞主键（IntegrityError）→ 回滚重读走更新路径，200 不裸 500。"""
    from app.models import SyncConfig as SyncConfigRow
    db_session.add(SyncConfigRow(
        id=1, system_host="h-old", system_port=8765,
        platform_id="pm-old", system_key="k-old",
    ))
    db_session.commit()

    real_get = sync_config_router._get_row
    calls = {"n": 0}

    def _race_get(db):
        calls["n"] += 1
        if calls["n"] == 1:
            return None  # 首次读：另一请求尚未提交（竞态窗口）
        return real_get(db)

    monkeypatch.setattr(sync_config_router, "_get_row", _race_get)
    resp = _put_config(client, system_host="h-new", platform_id="pm-new", system_key="")
    assert resp.status_code == 200
    body = resp.json()
    assert body["system_host"] == "h-new"
    assert body["platform_id"] == "pm-new"
    assert body["has_system_key"] is True  # 留空 = 不改
    assert calls["n"] >= 2
