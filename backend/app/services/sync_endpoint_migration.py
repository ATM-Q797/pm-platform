"""旧单行 sync_config → sync_endpoint 首行迁移（P1.5 附带逻辑，独立成服务层）。

独立成档（round-4 #3）：消除「路由层跨模块导入下划线私有函数」——process_data 与
sync_endpoints 两路由共用此迁移，改名/重构不再互相绊。
幂等：表空才迁。迁移受阻（旧值过不了值域闸）返回可读原因，由调用方上浮到用户面
（round-3 #2）——坏 key/坏 id 进 multipart 正文会破坏分片结构，挡迁移是对的，
但病根必须可见，不许让用户往「没建过标识」的错误方向排障。
"""
from __future__ import annotations

import logging

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import SyncConfig, SyncEndpoint
from app.schemas.sync_config import clean_platform_id, clean_system_key, validate_system_host

logger = logging.getLogger(__name__)


def ensure_migrated(db: Session) -> str | None:
    """旧单行 sync_config → 本表首行（幂等：表空才迁）。返回迁移受阻原因（None = 无事或已迁）。"""
    if db.scalar(select(func.count()).select_from(SyncEndpoint)):
        return None
    old = db.get(SyncConfig, 1)
    if old is None or not old.platform_id:
        return None
    try:
        # 值域闸全覆盖（round-4 #1 + round-5 #4 + round-6 #8）：platform_id/system_key 进
        # _build_multipart 正文、system_host 拼 URL、system_port 拼端口——存量坏值（旧单行入口弱校验留下的）
        # 一律在此拦截，拦截面与「迁移受阻」上浮口径对齐
        safe_pid = clean_platform_id(old.platform_id)
        safe_key = clean_system_key(old.system_key)
        safe_host = validate_system_host(old.system_host)
        if not isinstance(old.system_port, int) or not (1 <= old.system_port <= 65535):
            raise ValueError("system_port 越界（须 1..65535）")
    except ValueError as exc:
        logger.warning("旧配置迁移受阻：%s", exc)
        return "旧配置迁移受阻：%s——请到「对接配置」新建标识替代旧配置" % exc
    db.add(SyncEndpoint(
        platform_id=safe_pid, system_key=safe_key,
        system_host=safe_host, system_port=old.system_port,
        remark="自单行配置迁移", enabled=True,
    ))
    try:
        db.commit()
    except IntegrityError:
        # 唯一可能的冲突是并发迁移（另一请求已迁入同一 platform_id）——结果相同：行已在。
        # 其他约束失败也留 warning 线索，不再静默（round-6 #2）
        logger.warning("迁移 commit 撞约束（预期=并发迁移已迁入）：%s", old.platform_id)
        db.rollback()
    return None
