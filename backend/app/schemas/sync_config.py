"""数据同步配置的 Pydantic 模型（平台对接 P1 配置登记批）。

对应 docs/平台对接协议.md §一 登记面；回显脱敏规则见 SyncConfigOut。
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.models.sync_config import PROTOCOL_VERSION


class SyncConfigOut(BaseModel):
    """配置回显。system_key 永不回明文，只回是否已设置。"""
    configured: bool = False       # 登记是否齐备（host + platform_id + key 三项均有值）
    system_host: str = ""
    system_port: int = 8080
    platform_id: str = ""
    has_system_key: bool = False   # system_key 脱敏回显
    protocol_version: str = PROTOCOL_VERSION  # 单一来源（对照 H3 能力协商）
    updated_at: datetime | None = None


class SyncConfigUpdate(BaseModel):
    """配置更新。system_key 留空 = 不修改（保留现值）。"""
    system_host: str = Field(max_length=255, min_length=1)
    system_port: int = Field(ge=1, le=65535)
    platform_id: str = Field(max_length=64, min_length=1)
    system_key: str = Field(default="", max_length=255)

    @field_validator("system_host")
    @classmethod
    def _host_must_be_hostname_or_ip(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("本机地址不能为空")
        if "://" in v:
            raise ValueError("填主机名或 IP，不要带 http:// 等协议前缀")
        if any(ch.isspace() for ch in v):
            raise ValueError("本机地址不能包含空白字符")
        return v

    @field_validator("platform_id")
    @classmethod
    def _platform_id_nonblank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("platform_id 不能为空")
        return v


class TestConnectionResult(BaseModel):
    """连接测试结果（协议 H1 探活 GET /ping）。

    连不上是合法的阴性结果（ok=false + 可读原因），不抛裸异常。
    """
    ok: bool
    protocol_version: str | None = None
    latency_ms: int | None = None
    error: str | None = None
