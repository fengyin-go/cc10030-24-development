"""租约可排航段领域服务：航段检索、占用状态、保留/签认/撤销/候补与凭证办理。

核心业务规则：
1. 航段只能有一个当前凭证持有人；持有人才是“可签认人”。
2. 同一艘船同一时段只能有一个正式排期，后到的相交请求只能候补。
3. 保留未兑现时撤销只进入“撤销处理中”，原凭证继续有效。
4. 撤销回应到达后才释放占用，最早候补接续；晚到签认不能占用相交船期。
5. 超出租期（预计返航晚于退租时刻）的候选不能提交保留或签认。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.services.charter_lease import (
    CREDENTIAL_CANCEL_PENDING,
    CREDENTIAL_EXPIRED,
    CREDENTIAL_VALID,
    OCCUPYING_STATUSES,
    SEGMENT_MODULE,
    STATUS_EXPIRED,
    STATUS_FREE,
    STATUS_HELD,
    STATUS_SIGNED,
    find_segment,
    format_datetime,
    intervals_overlap,
    parse_datetime,
    same_vessel,
    segment_credential_valid,
    segment_lease_end,
    segment_return_time,
    segment_window,
    segment_within_lease,
    segments_for_voyage,
    validate_voyage_segment,
    vessel_name_of,
)
from app.store import store

REQUEST_MODULE = "_charter_request"

REQUEST_PENDING = "待处理"
REQUEST_CANCEL_PENDING = "撤销处理中"
REQUEST_FULFILLED = "已兑现"
REQUEST_CANCELLED = "已撤销"
REQUEST_WAITLIST = "候补中"
REQUEST_REJECTED = "已驳回"
REQUEST_CLOSED = "已完成"


def _next_id(module: str) -> int:
    rows = store.rows(module)
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _next_ticket(segment: dict[str, Any]) -> str:
    start, _ = segment_window(segment)
    date_part = start.strftime("%Y%m%d") if start else "00000000"
    same_day = [
        row for row in store.rows(REQUEST_MODULE)
        if str(row.get("待处理号", "")).startswith(f"REQ-{date_part}-")
    ]
    return f"REQ-{date_part}-{len(same_day) + 1:04d}"


def _segment_number_list(segment: dict[str, Any]) -> str:
    start, end = segment_window(segment)
    if start is None or end is None:
        return ""
    return f"{format_datetime(start)} 至 {format_datetime(end)}"


def _find_request(ticket: str) -> dict[str, Any] | None:
    wanted = str(ticket or "").strip()
    if not wanted:
        return None
    for row in store.rows(REQUEST_MODULE):
        if str(row.get("待处理号", "")).strip() == wanted:
            return row
    # 也允许直接传内部主键
    if wanted.isdigit():
        return store.find(REQUEST_MODULE, int(wanted))
    return None


def _active_requests(segment_id: int) -> list[dict[str, Any]]:
    rows = [
        row for row in store.rows(REQUEST_MODULE)
        if int(row.get("航段编号", 0) or 0) == int(segment_id)
    ]
    rows.sort(key=lambda row: int(row.get("排队序号", row.get("id", 0)) or 0))
    return rows


def _queue_number(segment_id: int) -> int:
    active = [
        row for row in _active_requests(segment_id)
        if row.get("status") not in (REQUEST_CANCELLED, REQUEST_REJECTED)
    ]
    return (max((int(row.get("排队序号", 0) or 0) for row in active), default=0)) + 1


def _segment_overlaps(left: dict[str, Any], right: dict[str, Any]) -> bool:
    if not same_vessel(left.get("租用船舶", ""), right.get("租用船舶", "")):
        return False
    left_start, left_end = segment_window(left)
    right_start, right_end = segment_window(right)
    if None in (left_start, left_end, right_start, right_end):
        return False
    return intervals_overlap(left_start, left_end, right_start, right_end)


def _conflicting_segment(segment: dict[str, Any], *, holder: str = "") -> dict[str, Any] | None:
    """同船、时段相交、且已被他人合法占用的航段。

    晚到请求即使落在另一条“空闲”航段上，只要与既有船期相交，也不能成为正式排期。
    """
    for other in store.rows(SEGMENT_MODULE):
        if str(other.get("id")) == str(segment.get("id")):
            continue
        if other.get("占用状态") not in OCCUPYING_STATUSES:
            continue
        if not _segment_overlaps(segment, other):
            continue
        other_holder = str(other.get("申请方", "") or "")
        if holder and same_applicant(other_holder, holder):
            # 同一申请人自己的既有占用，不算冲突
            continue
        credential_ok, _ = segment_credential_valid(other)
        if not credential_ok:
            continue
        return other
    return None


def _request_result(ok: bool, message: str, request: dict[str, Any] | None = None,
                    segment: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "ok": ok,
        "message": message,
        "待处理号": request.get("待处理号") if request else None,
        "request": request,
        "segment": segment,
    }


# ---------------------------------------------------------------------------
# 航段视图
# ---------------------------------------------------------------------------
def segment_view(segment: dict[str, Any], *, applicant: str | None = None) -> dict[str, Any]:
    """给检索接口补充动态字段：是否超出租期、是否能排期、当前可办状态。"""
    lease_end = segment_lease_end(segment)
    expected_return = segment_return_time(segment)
    over_lease = bool(
        lease_end and expected_return and expected_return > lease_end)
    within_lease, lease_message = segment_within_lease(segment)
    occupancy = segment.get("占用状态", STATUS_FREE)
    credential_ok, _ = segment_credential_valid(segment)
    holder = str(segment.get("申请方", "") or "")
    view = dict(segment)
    view["超出租期"] = "是" if over_lease else "否"
    view["可排期"] = "是" if within_lease and occupancy != STATUS_EXPIRED else "否"
    view["租期校验"] = lease_message
    view["可签认人"] = holder if credential_ok else ""
    view["凭证是否有效"] = "是" if credential_ok else "否"
    conflict = _conflicting_segment(segment, holder=holder or (applicant or ""))
    view["相交占用"] = (
        f"{conflict.get('租用船舶')} {conflict.get('可租时段起')} 至 "
        f"{conflict.get('可租时段止')}（{conflict.get('占用状态')}，"
        f"{conflict.get('申请方') or '无申请方'}）"
        if conflict else ""
    )
    if applicant:
        if credential_ok and same_applicant(holder, applicant):
            view["可办状态"] = "可凭凭证签认"
        elif conflict is not None:
            view["可办状态"] = "候补排队"
            view["候补原因"] = "与既有船期相交，不能取得正式排期"
        elif occupancy in OCCUPYING_STATUSES:
            view["可办状态"] = "候补排队"
        elif occupancy == STATUS_EXPIRED:
            view["可办状态"] = "航段已失效"
            for row in _active_requests(int(segment.get("id", 0) or 0)):
                if same_applicant(row.get("申请方"), applicant) and row.get("status") == REQUEST_WAITLIST:
                    view["可办状态"] = "候补可查询办理结果"
                    view["原办理结果"] = row.get("办理结果", "")
        elif within_lease:
            view["可办状态"] = "可提交保留或签认"
        else:
            view["可办状态"] = "超出租期，不能排期"
    return view


def same_applicant(left: Any, right: Any) -> bool:
    return str(left or "").strip().casefold() == str(right or "").strip().casefold()


def search_segments(
    *,
    voyage_id: str | int | None = None,
    vessel: str | None = None,
    contract_id: str | int | None = None,
    segment_id: str | int | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    occupancy: str | None = None,
    applicant: str | None = None,
    include_over_lease: bool = False,
    keyword: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    """按实际航次、船舶、合约和航段日期检索可排航段及占用状态。"""
    rows = list(store.rows(SEGMENT_MODULE))
    if segment_id not in (None, ""):
        rows = [row for row in rows if str(row.get("id", "")) == str(segment_id)]
    if voyage_id not in (None, ""):
        voyage = store.find("voyage", voyage_id) if str(voyage_id).isdigit() else None
        if voyage is not None:
            linked = {str(row.get("id")) for row in segments_for_voyage(voyage)}
            wanted = str(voyage_id)
            rows = [
                row for row in rows
                if str(row.get("id")) in linked
                or str(row.get("关联航次", "")) == wanted
                or str(row.get("凭证编号", "")) == str(
                    voyage.get("航段凭证") or voyage.get("凭证编号") or "")
            ]
        else:
            rows = [row for row in rows if str(row.get("关联航次", "")) == str(voyage_id)]
    if vessel:
        rows = [row for row in rows if same_vessel(row.get("租用船舶", ""), vessel)]
    if contract_id not in (None, ""):
        rows = [row for row in rows if str(row.get("合约编号", "")) == str(contract_id)]
    start_filter = parse_datetime(date_from) if date_from else None
    end_filter = parse_datetime(date_to, end_of_day=True) if date_to else None
    if start_filter or end_filter:
        filtered = []
        for row in rows:
            start, end = segment_window(row)
            if start is None or end is None:
                continue
            if start_filter and end < start_filter:
                continue
            if end_filter and start > end_filter:
                continue
            filtered.append(row)
        rows = filtered
    if occupancy:
        rows = [
            row for row in rows
            if occupancy.casefold() in str(row.get("占用状态", "")).casefold()
        ]
    if keyword:
        rows = [
            row for row in rows
            if keyword.casefold() in str(row.get("备注说明", "")).casefold()
            or keyword.casefold() in str(row.get("租用船舶", "")).casefold()
        ]
    items = [segment_view(row, applicant=applicant) for row in rows]
    if not include_over_lease:
        items = [item for item in items if item.get("可排期") == "是"]
    items.sort(key=lambda item: (item.get("可租时段起", ""), int(item.get("id", 0))))
    return items, len(items)


# ---------------------------------------------------------------------------
# 请求办理
# ---------------------------------------------------------------------------
def _mark_segment_holder(
    segment: dict[str, Any],
    applicant: str,
    credential: str,
    request_id: int,
) -> None:
    segment["占用状态"] = STATUS_HELD
    segment["status"] = STATUS_HELD
    segment["pending"] = True
    segment["申请方"] = applicant
    segment["凭证编号"] = credential
    segment["凭证状态"] = CREDENTIAL_VALID
    segment["关联请求"] = request_id


def _create_request_row(
    *,
    request_type: str,
    applicant: str,
    segment: dict[str, Any],
    status: str,
    queue: int,
    credential: str,
    can_sign: str,
    original_ticket: str = "",
    voyage_id: str | int = "",
) -> dict[str, Any]:
    request = {
        "id": _next_id(REQUEST_MODULE),
        "status": status,
        "pending": status in (REQUEST_PENDING, REQUEST_CANCEL_PENDING, REQUEST_WAITLIST),
        "abnormal": status == REQUEST_REJECTED,
        "待处理号": _next_ticket(segment),
        "请求类型": request_type,
        "申请方": applicant,
        "航段编号": segment.get("id"),
        "航段凭证": credential,
        "关联航次": voyage_id,
        "排队序号": queue,
        "可签认人": can_sign,
        "原待处理号": original_ticket,
        "办理结果": "",
        "提交时间": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "备注说明": "",
    }
    store.rows(REQUEST_MODULE).append(request)
    return request


def submit_request(
    segment_id: int | str,
    request_type: str,
    applicant: str,
    *,
    original_ticket: str = "",
    voyage_id: str | int = "",
) -> dict[str, Any]:
    """提交保留或签认请求；被占用时自动进入候补。"""
    if request_type not in ("保留", "签认"):
        return _request_result(False, "请求类型只能是「保留」或「签认」")
    applicant = str(applicant or "").strip()
    if not applicant:
        return _request_result(False, "缺少申请方")
    segment = find_segment(segment_id)
    if segment is None:
        return _request_result(False, f"航段 {segment_id} 不存在")

    within_lease, lease_msg = segment_within_lease(segment)
    if not within_lease:
        return _request_result(
            False, f"不能取得正式排期：{lease_msg}", segment=segment)
    if segment.get("占用状态") == STATUS_EXPIRED or segment.get("status") == STATUS_EXPIRED:
        return _request_result(False, "航段已失效，不能提交新的使用请求", segment=segment)

    # 同一申请方已在排队时，按“重新发出签认请求”的语义处理：
    # 保留/候补可以转成签认请求，并沿用原排队序号与原待处理号。
    existing = [
        row for row in _active_requests(int(segment["id"]))
        if row.get("status") not in (REQUEST_CANCELLED, REQUEST_REJECTED, REQUEST_FULFILLED)
        and same_applicant(row.get("申请方"), applicant)
    ]
    reissue_queue: int | None = None
    if existing and not (request_type == "签认" and existing[0].get("请求类型") == "保留"):
        return _request_result(
            True,
            f"已存在办理中的请求 {existing[0].get('待处理号')}，当前状态「{existing[0].get('status')}」",
            request=existing[0], segment=segment_view(segment, applicant=applicant),
        )
    if existing:
        # 从原办理结果重新发出同航段签认请求：原请求归档，
        # 新请求保留原排队位置，确保不会插到更早的候补之前。
        reissue_queue = min(int(row.get("排队序号", 0) or 0) for row in existing) or None
        for row in existing:
            if row.get("status") in (REQUEST_WAITLIST, REQUEST_PENDING, REQUEST_CANCEL_PENDING):
                original_ticket = original_ticket or str(row.get("待处理号", ""))
                row["status"] = REQUEST_CLOSED
                row["pending"] = False
                row["办理结果"] = (
                    f"已按原办理结果重新发出签认请求（原待处理号 {row.get('待处理号')}）"
                )

    holder = str(segment.get("申请方", "") or "")
    credential_ok, _ = segment_credential_valid(segment)
    credential = str(segment.get("凭证编号", "") or "")
    queue = reissue_queue or _queue_number(int(segment["id"]))

    if not credential_ok or not holder:
        conflict = _conflicting_segment(segment, holder=applicant)
        if conflict is not None:
            # 航段本身空闲，但与同船既有船期相交：晚到请求只能候补。
            request = _create_request_row(
                request_type=request_type, applicant=applicant, segment=segment,
                status=REQUEST_WAITLIST, queue=queue, credential="",
                can_sign=conflict.get("申请方", ""), original_ticket=original_ticket,
                voyage_id=voyage_id,
            )
            request["办理结果"] = (
                f"与 {conflict.get('申请方') or '既有船期'} 的航段 {conflict.get('id')} "
                "相交，已进入候补，不能取得正式排期"
            )
            return _request_result(
                True,
                f"{applicant} 已进入候补，待处理号 {request['待处理号']}；"
                "相交船期被占用期间不能取得正式排期",
                request=request, segment=segment_view(segment, applicant=applicant),
            )
        # 无人持有有效凭证：本次请求取得资格，签发航段凭证。
        credential = f"LEG-{str(segment.get('可租时段起', ''))[:10].replace('-', '')}-{int(segment['id']):02d}"
        request = _create_request_row(
            request_type=request_type, applicant=applicant, segment=segment,
            status=REQUEST_PENDING, queue=queue, credential=credential,
            can_sign=applicant, original_ticket=original_ticket, voyage_id=voyage_id,
        )
        _mark_segment_holder(segment, applicant, credential, int(request["id"]))
        return _request_result(
            True,
            f"{request_type}请求已受理，待处理号 {request['待处理号']}，可签认人 {applicant}",
            request=request, segment=segment_view(segment, applicant=applicant),
        )

    # 已有人持有凭证：本请求进入候补，不能占用相交船期。
    if same_applicant(holder, applicant):
        request = _create_request_row(
            request_type=request_type, applicant=applicant, segment=segment,
            status=REQUEST_PENDING, queue=queue, credential=credential,
            can_sign=holder, original_ticket=original_ticket, voyage_id=voyage_id,
        )
        request["办理结果"] = "沿用原保留凭证，可直接办理签认"
        return _request_result(
            True,
            f"沿用原凭证 {credential}，待处理号 {request['待处理号']}，可签认人 {holder}",
            request=request, segment=segment_view(segment, applicant=applicant),
        )

    request = _create_request_row(
        request_type=request_type, applicant=applicant, segment=segment,
        status=REQUEST_WAITLIST, queue=queue, credential="",
        can_sign=holder, original_ticket=original_ticket, voyage_id=voyage_id,
    )
    request["办理结果"] = (
        f"航段当前由 {holder} 持有凭证 {credential}，本请求进入候补"
        f"（排队 {queue}），不能占用与既有船期相交的时段"
    )
    return _request_result(
        True,
        f"{applicant} 已进入候补，待处理号 {request['待处理号']}；当前可签认人 {holder}",
        request=request, segment=segment_view(segment, applicant=applicant),
    )

def cancel_request(ticket: str, applicant: str = "") -> dict[str, Any]:
    """在前一笔保留尚未兑现时发起撤销：进入撤销处理中，原凭证继续有效。"""
    request = _find_request(ticket)
    if request is None:
        return _request_result(False, f"待处理号 {ticket} 不存在")
    segment = find_segment(request.get("航段编号"))
    if segment is None:
        return _request_result(False, f"航段 {request.get('航段编号')} 不存在", request=request)

    requester = str(applicant or request.get("申请方") or "").strip()
    if not same_applicant(requester, request.get("申请方")):
        return _request_result(False, "只有原申请人可以撤销自己的请求", request=request, segment=segment)

    if request.get("status") in (REQUEST_CANCELLED, REQUEST_FULFILLED):
        return _request_result(
            False, f"请求当前状态为「{request.get('status')}」，不能再撤销", request=request, segment=segment)
    if request.get("status") == REQUEST_CANCEL_PENDING:
        return _request_result(
            True, "撤销回应尚未到达，原凭证仍有效", request=request,
            segment=segment_view(segment, applicant=requester),
        )

    credential_ok, _ = segment_credential_valid(segment)
    if not credential_ok or not same_applicant(segment.get("申请方"), requester):
        return _request_result(False, "当前凭证不在此申请人手中，不能撤销", request=request, segment=segment)

    request["status"] = REQUEST_CANCEL_PENDING
    request["pending"] = True
    request["办理结果"] = (
        f"撤销申请已发出，待调度回应；原凭证 {segment.get('凭证编号')} 在回应到达前仍然有效"
    )
    segment["凭证状态"] = CREDENTIAL_CANCEL_PENDING
    return _request_result(
        True,
        f"撤销进入处理中，待处理号 {request.get('待处理号')}；回应到达前可签认人仍是 {segment.get('申请方')}",
        request=request, segment=segment_view(segment, applicant=requester),
    )


def respond_cancel(ticket: str, *, approve: bool = True, note: str = "") -> dict[str, Any]:
    """调度回应撤销：同意后释放占用，最早候补接续；晚到请求仍不能占相交船期。"""
    request = _find_request(ticket)
    if request is None:
        return _request_result(False, f"待处理号 {ticket} 不存在")
    segment = find_segment(request.get("航段编号"))
    if segment is None:
        return _request_result(False, f"航段 {request.get('航段编号')} 不存在", request=request)

    if request.get("status") != REQUEST_CANCEL_PENDING:
        return _request_result(
            False, f"请求当前状态为「{request.get('status')}」，没有待回应的撤销", request=request, segment=segment)

    if not approve:
        request["status"] = REQUEST_PENDING
        request["pending"] = True
        request["办理结果"] = note or "撤销被驳回，保留继续有效"
        segment["凭证状态"] = CREDENTIAL_VALID
        return _request_result(
            True, "撤销已驳回，原保留凭证继续有效", request=request,
            segment=segment_view(segment, applicant=request.get("申请方")),
        )

    holder = str(request.get("申请方", "") or "")
    request["status"] = REQUEST_CANCELLED
    request["pending"] = False
    request["办理结果"] = note or "撤销已同意，占用释放"
    segment["凭证状态"] = CREDENTIAL_EXPIRED
    segment["占用状态"] = STATUS_FREE
    segment["status"] = STATUS_FREE
    segment["pending"] = False
    segment["申请方"] = ""
    segment["关联请求"] = None

    # 撤销释放后，同一时段的下一笔请求（含相交航段上的候补）按排队顺序接续。
    promoted, waiting = _promote_queue(segment)
    if promoted is None:
        # 没有候补：旧凭证作废，航段回到可租，等待下一位申请人领取新凭证。
        segment["凭证状态"] = ""
        segment["凭证编号"] = ""
        message = "撤销已同意，占用已释放，航段恢复可租"
    else:
        message = (
            f"撤销已同意，候补 {promoted.get('申请方')} 已在航段 "
            f"{promoted.get('航段编号')} 接续持有凭证 {promoted.get('航段凭证')}；"
            "其余晚到请求仍不能占用相交船期"
        )
    if waiting:
        message += f"；{waiting} 笔仍候补"
    return _request_result(True, message, request=request, segment=segment_view(segment))


def _promote_queue(segment: dict[str, Any]) -> tuple[dict[str, Any] | None, int]:
    """按全局排队序号提升最早一笔候补，跨航段生效。

    同船的航段是相交的，甲撤销后应让最早排队的乙（无论其登记的航段是哪一条）
    接续；只提升本航段会漏掉“在相交航段上候补”的一方。
    """
    if str(segment.get("占用状态")) not in (STATUS_FREE, STATUS_EXPIRED):
        return None, 0
    candidates = [
        row for row in store.rows(REQUEST_MODULE)
        if row.get("status") == REQUEST_WAITLIST
        and _request_segment(row) is not None
        and _segment_overlaps(segment, _request_segment(row))
    ]
    candidates.sort(key=lambda row: int(row.get("排队序号", row.get("id", 0)) or 0))
    if not candidates:
        return None, 0

    picked = candidates[0]
    picked_segment = _request_segment(picked)
    if picked_segment is None:
        return None, len(candidates)
    if str(picked_segment.get("占用状态")) not in (STATUS_FREE, STATUS_EXPIRED):
        # 候选自己的航段也被占着，交给下一笔
        for row in candidates[1:]:
            picked_segment = _request_segment(row)
            if picked_segment is not None and str(picked_segment.get("占用状态")) in (
                    STATUS_FREE, STATUS_EXPIRED):
                picked = row
                break
        else:
            return None, len(candidates)

    credential = f"LEG-{str(picked_segment.get('可租时段起', ''))[:10].replace('-', '')}-{int(picked_segment['id']):02d}-B"
    picked["status"] = REQUEST_PENDING
    picked["pending"] = True
    picked["可签认人"] = picked.get("申请方")
    picked["航段凭证"] = credential
    picked["办理结果"] = "前一保留撤销已生效，候补按原排队顺序接续，可凭新凭证办理签认"
    _mark_segment_holder(picked_segment, str(picked.get("申请方", "")), credential, int(picked["id"]))
    picked_segment["status"] = STATUS_HELD

    waiting = 0
    for row in store.rows(REQUEST_MODULE):
        if row.get("status") != REQUEST_WAITLIST:
            continue
        row_segment = _request_segment(row)
        if row_segment is None or not _segment_overlaps(segment, row_segment):
            continue
        row["可签认人"] = str(picked.get("申请方", "") or "")
        row["办理结果"] = (
            f"同船航段由 {picked.get('申请方')} 接续持有凭证，本请求仍为候补，"
            "不能占用与既有船期相交的时段"
        )
        waiting += 1
    return picked, waiting


def _request_segment(request: dict[str, Any]) -> dict[str, Any] | None:
    return find_segment(request.get("航段编号"))


def sign_request(ticket: str, applicant: str, voyage_id: str | int) -> dict[str, Any]:
    """凭仍有有效的航段凭证办理航次签认，实际船和时段必须落在航段内。"""
    request = _find_request(ticket)
    if request is None:
        return _request_result(False, f"待处理号 {ticket} 不存在")
    segment = find_segment(request.get("航段编号"))
    if segment is None:
        return _request_result(False, f"航段 {request.get('航段编号')} 不存在", request=request)

    applicant = str(applicant or "").strip()
    current_signer = str(segment.get("申请方", "") or "")
    credential_ok, reason = segment_credential_valid(segment)
    conflict = _conflicting_segment(segment, holder=applicant)
    if conflict is not None:
        return _request_result(
            False,
            f"晚到签认不能占用相交船期：同船航段 {conflict.get('id')}"
            f"（{conflict.get('可租时段起')} 至 {conflict.get('可租时段止')}）正由 "
            f"{conflict.get('申请方') or '他人'} 持有凭证 {conflict.get('凭证编号')}",
            request=request, segment=segment_view(segment, applicant=applicant),
        )
    if not credential_ok:
        return _request_result(
            False, f"不能签认：{reason}", request=request,
            segment=segment_view(segment, applicant=applicant),
        )
    if not same_applicant(applicant, current_signer):
        return _request_result(
            False,
            f"当前可签认人是 {current_signer}，{applicant or '未提供申请方'} 不能凭该凭证确认航次",
            request=request, segment=segment_view(segment, applicant=applicant),
        )
    if request.get("status") not in (REQUEST_PENDING, REQUEST_CANCEL_PENDING):
        return _request_result(
            False, f"请求当前状态为「{request.get('status')}」，不能办理签认", request=request, segment=segment)
    if request.get("status") == REQUEST_CANCEL_PENDING:
        # 撤销回应未到，原凭证仍有效，但办理结果应如实提示。
        pass

    voyage = store.find("voyage", voyage_id) if str(voyage_id).isdigit() else None
    if voyage is None:
        return _request_result(False, f"航次 {voyage_id} 不存在", request=request, segment=segment)

    # 签认请求带着航段凭证：先把它关联到航次，再核对实际签认的船和时段。
    voyage["航段编号"] = segment.get("id")
    voyage["航段凭证"] = segment.get("凭证编号")

    ok, message, _ = validate_voyage_segment(voyage)
    if not ok:
        return _request_result(False, f"不能签认：{message}", request=request, segment=segment)
    if not same_vessel(segment.get("租用船舶", ""), voyage.get("船舶编号", "")):
        return _request_result(
            False, "实际签认的船舶与航段不一致", request=request, segment=segment)

    segment["占用状态"] = STATUS_SIGNED
    segment["status"] = STATUS_SIGNED
    segment["pending"] = False
    segment["关联航次"] = voyage.get("id")
    segment["凭证状态"] = "已使用"
    # 凭凭证签认即正式排期：航次同步进入“已签认”，不再停留在草稿。
    voyage["status"] = "已签认"
    voyage["pending"] = True
    voyage["abnormal"] = False
    request["status"] = REQUEST_FULFILLED
    request["pending"] = False
    request["关联航次"] = voyage.get("id")
    request["可签认人"] = applicant
    request["办理结果"] = (
        f"已凭凭证 {segment.get('凭证编号')} 签认航次 {voyage.get('id')}，"
        f"船 {vessel_name_of(voyage.get('船舶编号'))}，时段 {_segment_number_list(segment)}"
    )
    voyage["状态凭证"] = segment.get("凭证编号")
    voyage["航段凭证"] = segment.get("凭证编号")
    voyage["航段编号"] = segment.get("id")
    return _request_result(True, request["办理结果"], request=request, segment=segment_view(segment))


def expire_segment(segment_id: int | str, note: str = "") -> dict[str, Any]:
    """把占用标记为失效；原候补请求保留，仍可按原待处理号查询。"""
    segment = find_segment(segment_id)
    if segment is None:
        return _request_result(False, f"航段 {segment_id} 不存在")
    segment["占用状态"] = STATUS_EXPIRED
    segment["status"] = STATUS_EXPIRED
    segment["pending"] = False
    segment["凭证状态"] = CREDENTIAL_EXPIRED
    # 本航段及同船相交航段上的候补都要留下可查询的办理结果。
    for row in store.rows(REQUEST_MODULE):
        if row.get("status") != REQUEST_WAITLIST:
            continue
        row_segment = _request_segment(row)
        if row_segment is None:
            continue
        if int(row_segment.get("id", 0)) != int(segment["id"]) \
                and not _segment_overlaps(segment, row_segment):
            continue
        row["办理结果"] = note or "占用已失效，原候补仍可凭待处理号查询办理结果"
    return _request_result(True, "航段占用已标记失效", segment=segment_view(segment))


def request_view(request: dict[str, Any], applicant: str = "") -> dict[str, Any]:
    """办理结果查询视图：明确当前谁能凭有效凭证确认航次。"""
    segment = find_segment(request.get("航段编号"))
    view = dict(request)
    can_sign = ""
    credential_ok = False
    if segment is not None:
        credential_ok, reason = segment_credential_valid(segment)
        can_sign = str(segment.get("申请方", "") or "") if credential_ok else ""
        view["航段时段"] = _segment_number_list(segment)
        view["航段占用状态"] = segment.get("占用状态", "")
        view["航段凭证状态"] = segment.get("凭证状态", "")
        view["可签认人"] = can_sign
        view["凭证是否有效"] = "是" if credential_ok else "否"
        if not credential_ok:
            # 本航段可能空闲，但同船相交航段上的凭证仍然有效：
            # 查询时要能看到“现在到底谁能凭有效凭证确认航次”。
            conflict = _conflicting_segment(segment)
            if conflict is not None:
                can_sign = str(conflict.get("申请方", "") or "")
                view["可签认人"] = can_sign
                view["凭证是否有效"] = "是"
                view["有效凭证航段"] = conflict.get("id")
                view["有效凭证编号"] = conflict.get("凭证编号")
                view["不能签认原因"] = (
                    f"本航段与 {conflict.get('id')} 相交，凭证在 {can_sign} 手中"
                )
            else:
                view["不能签认原因"] = reason
    else:
        view["可签认人"] = ""
        view["凭证是否有效"] = "否"
        view["不能签认原因"] = "航段不存在或已归档"
    if applicant:
        view["查询方"] = applicant
        view["查询方能否签认"] = "是" if credential_ok and same_applicant(can_sign, applicant) else "否"
        if segment is not None:
            view["原航段可办事项"] = segment_view(segment, applicant=applicant).get("可办状态", "")
    return view


# ---------------------------------------------------------------------------
# 模块服务（供通用列表/导出使用，检索逻辑在 search_segments）
# ---------------------------------------------------------------------------
class CharterSegmentService(BaseModuleService):
    MODULE = SEGMENT_MODULE
    ENTITY = "可租航段"
    OPERATION_TERM = "保留航段"
    LIST_FIELDS = [
        "租用船舶", "合约编号", "可租时段起", "可租时段止", "预计返航",
        "退租日期", "占用状态", "凭证编号", "申请方", "关联航次", "备注说明",
    ]
    REQUIRED_FIELDS = ["租用船舶", "可租时段起", "可租时段止", "预计返航"]
    STATUS_ORDER = [STATUS_FREE, STATUS_HELD, STATUS_SIGNED, STATUS_EXPIRED]
    ACTION_RULES = {}
    NEGATIVE_ACTIONS = []

    def list_entries(self, *, filters=None, keyword=None, status=None, page=1, size=20,
                     applicant=None, include_over_lease=False):
        items, total = search_segments(
            vessel=(filters or {}).get("租用船舶"),
            contract_id=(filters or {}).get("合约编号"),
            date_from=(filters or {}).get("可租时段起"),
            date_to=(filters or {}).get("可租时段止"),
            occupancy=(filters or {}).get("占用状态"),
            applicant=applicant,
            include_over_lease=include_over_lease,
            keyword=keyword,
        )
        if status:
            items = [item for item in items if item.get("status") == status]
        total = len(items)
        start = (page - 1) * size
        return items[start:start + size], total

    def create_entry(self, values: dict[str, Any]):
        """航段必须挂在已签认的租约下；缺退租日期时从合约带入。"""
        entry, missing = super().create_entry(values)
        if entry is None:
            return None, missing
        contract_id = values.get("合约编号")
        contract = store.find("charter", contract_id) if str(contract_id or "").isdigit() else None
        if contract is None or contract.get("status") != "已签认":
            return None, f"创建航段失败：合约 {contract_id} 不存在或未签认"
        if not entry.get("退租日期"):
            entry["退租日期"] = contract.get("退租日期", "")
        ok, msg = segment_within_lease(entry)
        if not ok:
            return None, f"创建航段失败：{msg}"
        entry.update({
            "占用状态": STATUS_FREE,
            "凭证编号": "",
            "凭证状态": "",
            "申请方": "",
            "关联航次": "",
        })
        return entry, []

    def run_action(self, entry_id: int, action: str):
        segment = self.get_entry(entry_id)
        if segment is None:
            return None, f"航段 {entry_id} 不存在"
        if action in ("标记失效", "释放占用"):
            result = expire_segment(entry_id)
            return (segment, result["message"]) if result["ok"] else (None, result["message"])
        return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
