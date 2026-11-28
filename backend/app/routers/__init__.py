"""业务路由汇总：专用子路由在前，通用资源路由兜底。

租船合约的可租航段接口（/api/charter/segments 等）必须在通用
`/api/{module}/{entry_id}` 之前注册，否则会被动态路径抢先匹配。
"""
from __future__ import annotations

from app.routers import charter, resource

ROUTERS = [charter, resource]
