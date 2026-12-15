"""多实例对接端点 Pydantic 模型（P1.5）。key 明文仅 SyncEndpointKeyOut（生成/轮换一次性回显）；其余回显走 has_system_key + key_tail。"""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field, field_validator

from app.models.sync_config import DEFAULT_PORT
from app.schemas.sync_config import clean_platform_id, clean_system_key, validate_system_host


class SyncEndpointOut(BaseModel):
    """列表/详情回显：密钥永不回明文，只回尾 4 位便于辨识。"""
    id: int
    platform_id: str
    system_host: str
    system_port: int
    remark: str
    enabled: bool
    has_system_key: bool
    key_tail: str = ""            # 尾 4 位，如 "…abcd"
    created_at: datetime | None = None
    updated_at: datetime | None = None
    last_handshake_at: datetime | None = None
    last_handshake_ok: bool | None = None


class SyncEndpointCreate(BaseModel):
    """新建标识：key 留空 = 平台生成（用户口径①「Key 由平台生成后对应标识」）。"""
    platform_id: str = Field(max_length=64, min_length=1)
    system_host: str = Field(max_length=255, min_length=1)
    system_port: int = Field(ge=1, le=65535, default=DEFAULT_PORT)
    remark: str = Field(default="", max_length=255)
    system_key: str = Field(default="", max_length=255)

    @field_validator("system_host")
    @classmethod
    def _host(cls, v: str) -> str:
        return validate_system_host(v)

    @field_validator("platform_id")
    @classmethod
    def _pid(cls, v: str) -> str:
        return clean_platform_id(v)  # 单一来源（round-4 #1）

    @field_validator("system_key")
    @classmethod
    def _key(cls, v: str) -> str:
        v = clean_system_key(v)
        if v and len(v) < 8:
            raise ValueError("system_key 自填值至少 8 位（留空 = 平台生成）")
        return v


class SyncEndpointUpdate(BaseModel):
    """改地址/备注/启用；key 留空 = 不改（轮换走专用端点，语义不混）。
    remark / enabled 省略 = 不动（None 默认，round-6 #9）——防 PUT 省略字段静默点亮已停用端点。"""
    system_host: str = Field(max_length=255, min_length=1)
    system_port: int = Field(ge=1, le=65535)
    remark: str | None = Field(default=None, max_length=255)
    enabled: bool | None = None
    system_key: str = Field(default="", max_length=255)

    @field_validator("system_host")
    @classmethod
    def _host(cls, v: str) -> str:
        return validate_system_host(v)

    @field_validator("system_key")
    @classmethod
    def _key(cls, v: str) -> str:
        v = clean_system_key(v)
        if v and len(v) < 8:
            raise ValueError("system_key 自填值至少 8 位（留空 = 不改）")
        return v


class SyncEndpointKeyOut(BaseModel):
    """生成/轮换一次性回显（类大模型 API KEY 面板：展示一次 + 复制，关闭后不再显示）。"""
    id: int
    platform_id: str
    system_key: str            # 明文，仅此一次
    rotated: bool = False


class SyncSendRequest(BaseModel):
    """数据同步发包请求：选定实例发包（用户口径②；缺省 = 首个启用端点，单实例免选）。"""
    endpoint_id: int | None = None
    dry_run: bool = False


class SyncSendResult(BaseModel):
    """发包结果：一段回执原样透传（协议 §四 形状由本机 apply_pack 产出）。"""
    ok: bool
    batch_id: str = ""
    endpoint: str = ""
    dry_run: bool = False
    receipt: dict = {}
    error: str | None = None
    delivery: dict | None = None        # P4 接入：S4 交付数据落表摘要
    delivery_error: str | None = None   # P4 接入：交付拉取/落表失败的可读原因
