"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class CharterSegmentQuery(BaseModel):
    """可租航段检索条件；航次编号用于按实际航次反查关联航段。"""

    model_config = {"extra": "allow"}

    航次编号: str | int | None = None
    租用船舶: str | None = None
    合约编号: str | int | None = None
    可租时段起: str | None = None
    可租时段止: str | None = None
    占用状态: str | None = None
    申请方: str | None = None
    包含超期: bool | None = None
    keyword: str | None = None


class CharterRequestPayload(BaseModel):
    """保留/签认/撤销/回应请求的通用载荷；字段按动作取用。"""

    model_config = {"extra": "allow"}

    航段编号: str | int | None = None
    请求类型: str | None = None
    申请方: str | None = None
    待处理号: str | None = None
    原待处理号: str | None = None
    航次编号: str | int | None = None
    同意: bool | None = None
    结果: str | None = None
    备注: str | None = None
