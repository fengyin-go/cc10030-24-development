"""租船合约领域服务：合约→航段→航次签认的跨模块业务链路。

在原有合约状态流转之上，新增：
- 租约可用航段表：按预计返航日过滤掉晚于退租时刻的航段；
- 可租航段检索与占用状态；
- 保留 / 撤销 / 候补 / 签认请求与待处理号查询。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.charter_lease import (
    parse_datetime,
    same_vessel,
    segment_return_time,
)
from app.services.charter_segment import (
    REQUEST_MODULE,
    cancel_request,
    expire_segment,
    request_view,
    respond_cancel,
    search_segments,
    segment_view,
    sign_request,
    submit_request,
)
from app.store import store


class CharterService(BaseModuleService):
    MODULE = "charter"
    ENTITY = "合约单"
    OPERATION_TERM = "签认合约"
    LIST_FIELDS = ["租用船舶", "承租方", "日租金", "起租日期", "退租日期", "航区限制", "合约状态", "备注说明"]
    REQUIRED_FIELDS = ["租用船舶", "承租方", "日租金"]
    STATUS_ORDER = ["草稿", "待签认", "已签认", "已终止"]
    ACTION_RULES = {"签认合约": "已签认", "调整条款": "待签认", "终止合约": "已终止"}
    NEGATIVE_ACTIONS = []

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        # 终止合约时级联检查：该船舶是否有进行中航次
        if action == "终止合约":
            entry = store.find(self.MODULE, entry_id)
            if entry:
                vessel_name = entry.get("租用船舶", "")
                for voyage_row in store.rows("voyage"):
                    if str(voyage_row.get("船舶编号", "")) == vessel_name:
                        if voyage_row.get("status") not in ("已完成",):
                            return None, f"终止合约失败：船舶 {vessel_name} 存在未完成航次 {voyage_row.get('id', '')}"
                # 还有未撤销的有效航段凭证时也不能直接终止
                for segment in store.rows("charter_segment"):
                    if (str(segment.get("合约编号", "")) == str(entry_id)
                            and segment.get("凭证状态") in ("有效", "撤销处理中")):
                        return None, (
                            f"终止合约失败：航段 {segment.get('id')} 仍有有效凭证 "
                            f"{segment.get('凭证编号')}，请先撤销或标记失效")
        return super().run_action(entry_id, action)

    # ------------------------------------------------------------------
    # 合约页：租约可用航段表
    # ------------------------------------------------------------------
    def lease_segments(self, entry_id: int, *, include_over_lease: bool = False) -> dict[str, Any]:
        """返回合约下可用航段，并默认按预计返航日筛掉晚于退租日的部分。"""
        contract = store.find(self.MODULE, entry_id)
        if contract is None:
            return {"ok": False, "message": f"合约 {entry_id} 不存在", "items": [], "filtered": []}

        lease_end = parse_datetime(contract.get("退租日期"), end_of_day=True)
        usable: list[dict[str, Any]] = []
        filtered: list[dict[str, Any]] = []
        for segment in store.rows("charter_segment"):
            if str(segment.get("合约编号", "")) != str(entry_id):
                continue
            if not same_vessel(segment.get("租用船舶", ""), contract.get("租用船舶", "")):
                continue
            expected_return = segment_return_time(segment)
            over_lease = bool(lease_end and expected_return and expected_return > lease_end)
            view = segment_view(segment)
            if over_lease:
                view["不可用原因"] = (
                    f"预计返航 {view.get('预计返航')} 晚于退租日 {contract.get('退租日期')}，"
                    "超出租期的候选不能取得正式排期"
                )
                filtered.append(view)
            else:
                usable.append(view)

        items = (usable + filtered) if include_over_lease else usable
        items.sort(key=lambda item: str(item.get("可租时段起", "")))
        return {
            "ok": True,
            "message": (
                f"可用航段 {len(usable)} 条"
                + (f"，已按预计返航日筛掉 {len(filtered)} 条晚于退租日的候选" if filtered else "")
            ),
            "合约编号": entry_id,
            "退租日期": contract.get("退租日期"),
            "items": items,
            "filtered": filtered,
            "total": len(items),
        }

    # ------------------------------------------------------------------
    # 航段检索 / 使用请求
    # ------------------------------------------------------------------
    def search(self, params: dict[str, Any]) -> dict[str, Any]:
        applicant = str(params.get("申请方") or "").strip() or None
        items, total = search_segments(
            voyage_id=params.get("航次编号") or params.get("航次"),
            vessel=params.get("租用船舶") or params.get("船舶"),
            contract_id=params.get("合约编号"),
            segment_id=params.get("航段编号") or params.get("航段"),
            date_from=params.get("可租时段起") or params.get("开始日期"),
            date_to=params.get("可租时段止") or params.get("结束日期"),
            occupancy=params.get("占用状态"),
            applicant=applicant,
            include_over_lease=_truthy(params.get("包含超期")),
            keyword=params.get("keyword") or params.get("关键字"),
        )
        return {"ok": True, "items": items, "total": total, "申请方": applicant or ""}

    def request_history(self, *,
                        ticket: str | None = None,
                        applicant: str | None = None,
                        segment_id: str | int | None = None,
                        status: str | None = None) -> dict[str, Any]:
        """按待处理号 / 申请方 / 航段查询办理流水。"""
        rows = list(store.rows(REQUEST_MODULE))
        if ticket:
            wanted = str(ticket).strip()
            rows = [row for row in rows if str(row.get("待处理号", "")) == wanted]
        if applicant:
            rows = [
                row for row in rows
                if str(row.get("申请方", "")).strip().casefold() == applicant.strip().casefold()
            ]
        if segment_id not in (None, ""):
            rows = [row for row in rows if str(row.get("航段编号", "")) == str(segment_id)]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        items = [request_view(row, applicant=applicant or "") for row in rows]
        return {"ok": True, "items": items, "total": len(items)}

    def query_ticket(self, ticket: str, applicant: str = "") -> dict[str, Any]:
        result = self.request_history(ticket=ticket)
        if not result["items"]:
            return {"ok": False, "message": f"待处理号 {ticket} 不存在", "items": []}
        item = result["items"][0]
        if applicant:
            item = request_view(
                next(row for row in store.rows(REQUEST_MODULE)
                     if str(row.get("待处理号", "")) == str(ticket)),
                applicant=applicant,
            )
        return {
            "ok": True,
            "message": f"当前可签认人：{item.get('可签认人') or '无'}",
            "item": item,
            "items": [item],
        }

    def submit(self, payload: dict[str, Any]) -> dict[str, Any]:
        return submit_request(
            payload.get("航段编号") or payload.get("航段") or "",
            str(payload.get("请求类型") or "保留").strip(),
            str(payload.get("申请方") or "").strip(),
            original_ticket=str(payload.get("原待处理号") or "").strip(),
            voyage_id=payload.get("航次编号") or payload.get("航次") or "",
        )

    def cancel(self, payload: dict[str, Any]) -> dict[str, Any]:
        return cancel_request(
            str(payload.get("待处理号") or "").strip(),
            str(payload.get("申请方") or "").strip(),
        )

    def respond(self, payload: dict[str, Any]) -> dict[str, Any]:
        approve = payload.get("同意")
        if approve is None:
            approve = str(payload.get("结果") or "同意") in ("同意", "通过", "approve", "true")
        return respond_cancel(
            str(payload.get("待处理号") or "").strip(),
            approve=bool(approve),
            note=str(payload.get("备注") or ""),
        )

    def sign(self, payload: dict[str, Any]) -> dict[str, Any]:
        return sign_request(
            str(payload.get("待处理号") or "").strip(),
            str(payload.get("申请方") or "").strip(),
            payload.get("航次编号") or payload.get("航次") or "",
        )

    def expire(self, payload: dict[str, Any]) -> dict[str, Any]:
        return expire_segment(
            payload.get("航段编号") or payload.get("航段") or "",
            note=str(payload.get("备注") or ""),
        )


def _truthy(value: Any) -> bool:
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() not in ("", "0", "false", "no", "否")
