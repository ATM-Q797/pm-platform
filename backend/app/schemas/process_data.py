"""项目过程数据汇聚的 Pydantic 模型（P2 导出 + P3 专题主数据批 + P5 日级决策）。"""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class DecisionCreate(BaseModel):
    """日级决策（设计 §2.3）：确认=confirm→决策库；否决=reject→清除不入库。"""
    target_type: Literal["project", "topic"]
    target_code: str = Field(min_length=1, max_length=64)
    timeline_day: str = Field(min_length=1, max_length=16)
    decision: Literal["confirm", "reject"]


class TopicMasterOut(BaseModel):
    """专题主数据回显。"""
    id: int
    topic_code: str
    display_name: str
    criteria_desc: str
    keywords: str
    exclude_words: str
    senders: str
    enabled: bool
    created_by: int | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class TopicMasterCreate(BaseModel):
    """专题录入。多值字段「｜」分隔（本机 anchor_pool 拆分契约）；留空允许（判据描述建议必填——
    它是 LLM 判定的锚文本，垃圾进垃圾出，故非空校验）。"""
    topic_code: str = Field(max_length=64, min_length=1)
    display_name: str = Field(max_length=255, min_length=1)
    criteria_desc: str = Field(max_length=2000, min_length=1)
    keywords: str = Field(default="", max_length=2000)
    exclude_words: str = Field(default="", max_length=2000)
    senders: str = Field(default="", max_length=2000)
    enabled: bool = True

    @field_validator("topic_code")
    @classmethod
    def _code_must_be_clean(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("topic_code 不能为空")
        if any(ch.isspace() for ch in v):
            raise ValueError("topic_code 不能包含空白字符")
        if "｜" in v or "|" in v:
            raise ValueError("topic_code 不能包含「｜」分隔符（该符保留给多值字段）")
        return v

    @field_validator("display_name")
    @classmethod
    def _display_nonblank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("显示名不能为空")
        return v

    @field_validator("criteria_desc")
    @classmethod
    def _desc_nonblank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("判据描述不能为空——它是 LLM 判定的锚文本")
        return v


class TopicImportRowSkip(BaseModel):
    """导入跳过行（重复码——一个码一个语义，既有行零触碰；批 专题清单导入导出）。"""
    row: int
    code: str


class TopicImportRowFail(BaseModel):
    """导入失败行（行级校验不过——CSV 物理行号 + 校验原因上浮）。"""
    row: int
    reason: str


class TopicImportResult(BaseModel):
    """专题清单批量导入结果。ok 恒 true——整体拒绝一律走 400（设计档 §2.1）。"""
    ok: bool = True
    total: int
    created: int
    skipped: int
    failed: int
    skipped_rows: list[TopicImportRowSkip] = []
    failed_rows: list[TopicImportRowFail] = []
