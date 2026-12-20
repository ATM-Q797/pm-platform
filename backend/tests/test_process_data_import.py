"""专题清单批量导入（批 #90 专节独立档）——导入端点 + 校验域/跳过/拒绝/权限/往返。

用例 ①–⑨ 对应批档 §2 T4 与验收对照 AC2/AC3/AC4/AC5/AC6/AC7/AC8；
夹具 db_session/client 复用 conftest.py（无新增夹具）；
HEAD_TOPICS 与 routers/process_data.py 同源逐字（协议 §三 7 列）。
"""
from __future__ import annotations

import csv
import io

HEAD_TOPICS = ["topic_code", "显示名", "判据描述", "主题词", "排除词", "发件人", "是否启用"]


def _csv_file(rows: list[list[str]]) -> bytes:
    """按 7 列契约造 CSV 字节流（csv.writer 写转义——与导出端点同尺反向）。BOM 面由
    用例⑨走真实导出字节覆盖（评审 round2 #6：本 helper 不再造 BOM 变体）。"""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(HEAD_TOPICS)
    for r in rows:
        w.writerow(r)
    return buf.getvalue().encode("utf-8")


def _post_import(client, data: bytes, filename: str = "topics.csv"):
    return client.post(
        "/api/process-data/topics/master/import",
        files={"file": (filename, data, "text/csv")},
    )


def _make_topic(db_session, code, name="专题", desc="判据", kw="", ex="", senders="", enabled=True):
    from app.models import TopicMaster
    t = TopicMaster(topic_code=code, display_name=name, criteria_desc=desc,
                    keywords=kw, exclude_words=ex, senders=senders, enabled=enabled)
    db_session.add(t)
    db_session.commit()
    return t


# ── 用例①（AC3）：合法混合文件导入成功——三分项计数与和 = total ──

def test_import_mixed_counts_and_list(client):
    rows = [
        ["cert", "认证与合规", "认证进度类邮件", "CE｜认证", "", "", "是"],
        ["manual", "手册与说明", "手册使用咨询类", "", "废料", "张三", "否"],
    ]
    resp = _post_import(client, _csv_file(rows))
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert body["total"] == 2
    assert body["created"] == 2 and body["skipped"] == 0 and body["failed"] == 0
    assert body["created"] + body["skipped"] + body["failed"] == body["total"]
    lst = client.get("/api/process-data/topics/master").json()
    assert len(lst) == 2 and {t["topic_code"] for t in lst} == {"cert", "manual"}
    by_code = {t["topic_code"]: t for t in lst}
    assert by_code["cert"]["enabled"] is True and by_code["manual"]["enabled"] is False


# ── 用例②（AC5）：文件内互重 + 对库重复码跳过，既有行零触碰 ──

def test_import_duplicate_skip_keeps_existing_untouched(client, db_session):
    _make_topic(db_session, "cert", name="既有专题", desc="既有判据")
    rows = [
        ["cert", "新名", "新判据", "", "", "", "是"],    # 行2：对库重复 → 跳过
        ["dup", "第一个", "判据一", "", "", "", "是"],   # 行3：文件内首现 → 入库
        ["dup", "第二个", "判据二", "", "", "", "是"],   # 行4：文件内互重 → 跳过
    ]
    body = _post_import(client, _csv_file(rows)).json()
    assert body["total"] == 3
    assert body["created"] == 1 and body["skipped"] == 2 and body["failed"] == 0
    assert {(s["row"], s["code"]) for s in body["skipped_rows"]} == {(2, "cert"), (4, "dup")}
    lst = client.get("/api/process-data/topics/master").json()
    by_code = {t["topic_code"]: t for t in lst}
    assert by_code["cert"]["display_name"] == "既有专题"  # 既有行零触碰
    assert by_code["cert"]["criteria_desc"] == "既有判据"
    assert by_code["dup"]["display_name"] == "第一个"     # 文件内首现合法行入库


# ── 用例③（AC4）：非法行失败带物理行号 + validator 原文上浮，合法行照常处理 ──

def test_import_invalid_rows_fail_with_lineno_and_reason(client):
    rows = [
        ["   ", "显示名", "判据", "", "", "", "是"],     # 行2：空码（strip 后空 → validator 文案）
        ["a b", "显示名", "判据", "", "", "", "是"],     # 行3：码含空白
        ["a｜b", "显示名", "判据", "", "", "", "是"],    # 行4：码含分隔符
        ["ok1", "  ", "判据", "", "", "", "是"],         # 行5：显示名全空白（min_length 过、validator 拦）
        ["ok2", "显示名", "  ", "", "", "", "是"],       # 行6：判据全空白 → 锚文本文案
        ["ok3", "显示名", "判据", "", "", "", "未知"],   # 行7：启用列异值
        ["ok4", "显示名", "判据", "", "", "", ""],       # 行8：启用列空值——不默认，行失败
    ]
    body = _post_import(client, _csv_file(rows)).json()
    assert body["total"] == 7
    assert body["failed"] == 7 and body["created"] == 0 and body["skipped"] == 0
    fails = {f["row"]: f["reason"] for f in body["failed_rows"]}
    assert fails[2] == "topic_code 不能为空"
    assert fails[3] == "topic_code 不能包含空白字符"
    assert fails[4] == "topic_code 不能包含「｜」分隔符（该符保留给多值字段）"
    assert fails[5] == "显示名不能为空"
    assert fails[6] == "判据描述不能为空——它是 LLM 判定的锚文本"
    assert fails[7] == "是否启用必须为「是」或「否」"
    assert fails[8] == "是否启用必须为「是」或「否」"
    assert client.get("/api/process-data/topics/master").json() == []


def test_import_partial_success_mixed_rows(client):
    """AC4/R5 部分成功核心语义：同文件含失败行 + 合法行 → 合法行照常入库（不是全败才处理）。"""
    rows = [
        ["good1", "合法行", "判据", "", "", "", "是"],      # 行2：合法 → 入库
        ["bad｜code", "失败行", "判据", "", "", "", "是"],  # 行3：失败（码含分隔符）
    ]
    body = _post_import(client, _csv_file(rows)).json()
    assert body["total"] == 2
    assert body["created"] == 1 and body["skipped"] == 0 and body["failed"] == 1
    assert body["failed_rows"][0]["row"] == 3
    assert body["failed_rows"][0]["reason"] == "topic_code 不能包含「｜」分隔符（该符保留给多值字段）"
    assert [t["topic_code"] for t in client.get("/api/process-data/topics/master").json()] == ["good1"]


def test_import_zero_length_cells_fail_with_reason(client):
    """零长单元格（真空串）——pydantic min_length 先于 field_validator（TopicMasterCreate 定义序），
    行失败原因为约束消息（英文）——与单条录入通道同源同行为（R2 单源：同一模型同一文案域），
    不钉英文逐字，钉「行失败 + 非空原因 + 零入库」这个行为。"""
    body = _post_import(client, _csv_file([
        ["z1", "", "判据", "", "", "", "是"],
        ["z2", "显示名", "", "", "", "", "是"],
    ])).json()
    assert body["total"] == 2 and body["failed"] == 2 and body["created"] == 0
    reasons = {f["row"]: f["reason"] for f in body["failed_rows"]}
    assert reasons[2] and reasons[3]          # 均带非空原因（不静默）
    assert client.get("/api/process-data/topics/master").json() == []


def test_import_column_count_rows_fail_with_lineno(client):
    """列数 ≠ 7 的行逐行失败（行号+原因上浮、零入库）——设计档 §2.2 步4 首分支。"""
    body = _post_import(client, _csv_file([
        ["c6", "名", "判据", "", "", "是"],              # 行2：6 列
        ["c8", "名", "判据", "", "", "", "是", "多"],    # 行3：8 列
    ])).json()
    assert body["total"] == 2 and body["failed"] == 2 and body["created"] == 0
    fails = {f["row"]: f["reason"] for f in body["failed_rows"]}
    assert fails[2] == "列数不足/超出（6 列）"
    assert fails[3] == "列数不足/超出（8 列）"
    assert client.get("/api/process-data/topics/master").json() == []


def test_import_blank_lines_not_data_rows(client):
    """文件尾空行不是数据行：不计 total、不报「0 列」费解失败（评审 round1 #3）。"""
    head_b = "topic_code,显示名,判据描述,主题词,排除词,发件人,是否启用\n".encode("utf-8")
    data = head_b + "b1,名,判据,,,,是\n\n".encode("utf-8")   # 7 列数据行 + 尾部空行
    body = _post_import(client, data).json()
    assert body["total"] == 1 and body["created"] == 1
    assert body["failed"] == 0 and body["failed_rows"] == []


def test_import_empty_code_cell_still_fails_with_reason(client):
    """空码单元格（全空串）——pydantic min_length 先于 field_validator，行仍失败且带原因上浮
    （不静默；文案为 pydantic 约束消息，不钉逐字——钉「行失败 + 非空原因」这个行为）。"""
    body = _post_import(client, _csv_file([["", "名", "判据", "", "", "", "是"]])).json()
    assert body["failed"] == 1 and body["created"] == 0
    assert body["failed_rows"][0]["row"] == 2 and body["failed_rows"][0]["reason"]


# ── 用例④⑤（AC6）：坏文件整体拒绝且零数据变更 ──

def test_import_rejects_bad_files_zero_change(client, db_session):
    _make_topic(db_session, "keep", name="既有", desc="判据")
    before = client.get("/api/process-data/topics/master").json()

    bad_head = "code,显示名,判据描述,主题词,排除词,发件人,是否启用\nx,名,判据,,,,,是\n".encode("utf-8")
    r1 = _post_import(client, bad_head)
    assert r1.status_code == 400
    assert "表头不符" in r1.json()["detail"] and "topic_code" in r1.json()["detail"]  # 期望表头回显

    r2 = _post_import(client, b"")                    # 零字节
    assert r2.status_code == 400 and "文件为空" in r2.json()["detail"]
    r3 = _post_import(client, b"\xef\xbb\xbf")        # 仅 BOM
    assert r3.status_code == 400 and "文件为空" in r3.json()["detail"]

    r4 = _post_import(client, "专题码,显示名,判据描述,主题词,排除词,发件人,是否启用\n".encode("gbk"))
    assert r4.status_code == 400 and "UTF-8" in r4.json()["detail"]

    # csv.Error 真实触发面（Python 3.14 csv 实测）：字段超 131072 上限 → reader 迭代抛
    # _csv.Error（NUL 字节不触发——探针实测照常解析）。本探针钉「非法 CSV → 400」这个闸。
    head_b = "topic_code,显示名,判据描述,主题词,排除词,发件人,是否启用\n".encode("utf-8")
    huge_row = ("x" * 200000 + ",名,判据,,,,,是\n").encode("utf-8")
    r5 = _post_import(client, head_b + huge_row)
    assert r5.status_code == 400 and "不是合法 CSV" in r5.json()["detail"]

    assert client.get("/api/process-data/topics/master").json() == before  # 零数据变更


# ── 用例⑦（AC7）：非 admin 403（端点族同锁）──

def test_import_admin_only(client, db_session):
    from app.core.security import hash_password
    from app.models import User
    db_session.add(User(username="tviewer_imp", name="观察者", role="viewer",
                        password_hash=hash_password("testpass"), must_change_password=False))
    db_session.commit()
    client.post("/api/auth/logout")
    client.post("/api/auth/login", json={"username": "tviewer_imp", "password": "testpass"})
    resp = _post_import(client, _csv_file([["x", "名", "判据", "", "", "", "是"]]))
    assert resp.status_code == 403


# ── 用例⑧（AC2）：空主数据导出 = 仅表头 + BOM（此前无钉，本批补）──

def test_export_topics_empty_master_header_only(client):
    resp = client.get("/api/process-data/export/topics")
    assert resp.status_code == 200
    assert resp.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.reader(io.StringIO(resp.content.decode("utf-8-sig"))))
    assert rows == [HEAD_TOPICS]
    assert len(resp.content.decode("utf-8-sig").strip().splitlines()) == 1


# ── 用例⑨：导出（带 BOM）→ 回导 = 全部跳过、既有行零触碰（BOM 剥除 + 编解码同尺往返）──

def test_export_import_roundtrip_with_bom(client, db_session):
    _make_topic(db_session, "rt1", name="专题一", desc="判据一", kw="k1｜k2", ex="x1",
                senders="张三", enabled=True)
    _make_topic(db_session, "rt2", name="专题二", desc="判据二", enabled=False)
    exported = client.get("/api/process-data/export/topics").content
    assert exported.startswith(b"\xef\xbb\xbf")          # 平台导出带 BOM（回导必须剥）
    body = _post_import(client, exported).json()
    assert body["ok"] is True
    assert body["total"] == 2
    assert body["created"] == 0 and body["skipped"] == 2 and body["failed"] == 0
    assert {s["code"] for s in body["skipped_rows"]} == {"rt1", "rt2"}
    lst = client.get("/api/process-data/topics/master").json()
    assert len(lst) == 2                                  # 未新增
    by_code = {t["topic_code"]: t for t in lst}
    assert by_code["rt1"]["keywords"] == "k1｜k2" and by_code["rt1"]["enabled"] is True
    assert by_code["rt2"]["enabled"] is False
