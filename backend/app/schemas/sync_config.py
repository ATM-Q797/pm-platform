"""数据同步配置的 Pydantic 模型（平台对接 P1 配置登记批）。

对应 docs/平台对接协议.md §一 登记面；回显脱敏规则见 SyncConfigOut。
"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.models.sync_config import DEFAULT_PORT, PROTOCOL_VERSION


class SyncConfigOut(BaseModel):
    """配置回显。system_key 永不回明文，只回是否已设置。"""
    configured: bool = False       # 登记是否齐备（host + platform_id + key 三项均有值）
    system_host: str = ""
    system_port: int = DEFAULT_PORT
    platform_id: str = ""
    has_system_key: bool = False   # system_key 脱敏回显
    protocol_version: str = PROTOCOL_VERSION  # 单一来源（对照 H3 能力协商）
    updated_at: datetime | None = None


def validate_system_host(v: str) -> str:
    """本机地址校验（入口写入与存量行读取共用，评审补修#1/#二轮1）。

    含 URL 分隔符的值直拼 `http://<host>:<port>/ping` 会吞端口误导排障，
    因此入口与拼 URL 前两道同一把尺。抛 ValueError 带可读原因。
    """
    v = v.strip()
    if not v:
        raise ValueError("本机地址不能为空")
    if "://" in v:
        raise ValueError("填主机名或 IP，不要带 http:// 等协议前缀")
    if any(ch.isspace() for ch in v):
        raise ValueError("本机地址不能包含空白字符")
    if any(ch in v for ch in ":/?#@"):
        raise ValueError("本机地址只填主机名或 IPv4（暂不支持 IPv6 字面量）；不要带端口/路径/查询/凭据分隔符")
    return v


def clean_system_key(v: str) -> str:
    """system_key 值域尺（单一来源，round-3 #3）：strip 后拒空白/控制字符、放行空串（留空=不改语义）。
    含 CR/LF 的 key 进 multipart 正文会破坏分片结构——新端点入口、旧单行入口、迁移拷贝共用此尺。"""
    v = (v or "").strip()
    if v and (any(ch.isspace() for ch in v) or any(ord(ch) < 0x20 for ch in v)):
        raise ValueError("system_key 不能含空白或控制字符")
    return v


def clean_platform_id(v: str) -> str:
    """platform_id 值域尺（单一来源，与 clean_system_key 并列；round-4 #1）：
    strip 后非空、禁空白/控制字符（含 CR/LF）与 URL 形（://）——platform_id 与 key
    一同进 multipart 正文，CR/LF 破坏分片结构是同一类注入面，两把尺同紧。"""
    v = (v or "").strip()
    if not v:
        raise ValueError("platform_id 不能为空")
    if "://" in v or any(ch.isspace() for ch in v) or any(ord(ch) < 0x20 for ch in v):
        raise ValueError("platform_id 不能含空白字符或 URL 分隔符")
    return v


class SyncConfigUpdate(BaseModel):
    """配置更新。system_key 留空 = 不修改（保留现值）。"""
    system_host: str = Field(max_length=255, min_length=1)
    system_port: int = Field(ge=1, le=65535)
    platform_id: str = Field(max_length=64, min_length=1)
    system_key: str = Field(default="", max_length=255)

    @field_validator("system_key")
    @classmethod
    def _key_no_cr(cls, v: str) -> str:
        return clean_system_key(v)  # 同一把尺（round-3 #3 单一来源）；round-2 #1 的旧单行入口闸

    @field_validator("system_host")
    @classmethod
    def _host_must_be_hostname_or_ip(cls, v: str) -> str:
        return validate_system_host(v)

    @field_validator("platform_id")
    @classmethod
    def _platform_id_nonblank(cls, v: str) -> str:
        return clean_platform_id(v)  # 同一把尺（round-4 #1）：旧单行入口不再只拒空白整串


class TestConnectionResult(BaseModel):
    """连接测试结果（协议 H1 探活 GET /ping）。

    连不上是合法的阴性结果（ok=false + 可读原因），不抛裸异常。
    """
    ok: bool
    protocol_version: str | None = None
    latency_ms: int | None = None
    error: str | None = None


class HandshakeResult(BaseModel):
    """握手测试结果（协议 H1→H2 两段链）：两段各自呈现，诊断时一眼定位卡在哪段。"""
    ok: bool                          # 全链通过（H1+H2 均 ok）
    ping_ok: bool                     # H1 探活
    handshake_ok: bool | None = None  # H2 身份对齐（H1 败时 None）
    pool_version: str | None = None   # 本机锚定池版本（H2 回显）
    watermarks: list[dict] | None = None  # 增量水位（folder/last_uid/last_sync_at）
    warning: str | None = None        # 时钟漂移等非致命警告
    error: str | None = None          # 可读失败原因（含 E 码）
    error_stage: str | None = None    # 失败段：config / ping / handshake
