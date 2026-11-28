"""租约航段领域辅助：时间解析、租期边界、航段检索与凭证校验的共享逻辑。

业务背景：
- 租船合约的租期到某个具体时刻（例如 12 月 21 日中午），而不是整日。
- 可租航段是租期内可以被编排的窗口，带“占用状态”和“可租航段凭证”。
- 航次只有在关联的航段凭证仍有效、船名一致、时段落在航段窗口内时才能签认。

这些函数既供租船合约服务使用，也供航次编排服务做跨模块校验。
"""
from __future__ import annotations

from datetime import datetime, time
from typing import Any

from app.store import store

SEGMENT_MODULE = "charter_segment"

STATUS_FREE = "可租"
STATUS_HELD = "保留中"
STATUS_SIGNED = "已签认"
STATUS_EXPIRED = "已失效"

CREDENTIAL_VALID = "有效"
CREDENTIAL_CANCEL_PENDING = "撤销处理中"
CREDENTIAL_EXPIRED = "已失效"

OCCUPYING_STATUSES = (STATUS_HELD, STATUS_SIGNED)


# ---------------------------------------------------------------------------
# 时间
# ---------------------------------------------------------------------------
def parse_datetime(value: Any, *, end_of_day: bool = False) -> datetime | None:
    """兼容 ``2026-12-21``、``2026-12-21 12:00``、ISO ``T`` 分隔三种写法。"""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    text = text.replace("T", " ").replace("/", "-")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            parsed = datetime.strptime(text, fmt)
        except ValueError:
            continue
        if fmt == "%Y-%m-%d" and end_of_day:
            return datetime.combine(parsed.date(), time(23, 59, 59))
        return parsed
    return None


def format_datetime(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M")


def intervals_overlap(start_a: datetime, end_a: datetime, start_b: datetime, end_b: datetime) -> bool:
    """闭区间重叠判断；半开区间 ``[start, end)`` 更贴合船期，但首尾相接也视为冲突。"""
    return start_a <= end_b and end_a >= start_b


# ---------------------------------------------------------------------------
# 船舶 / 合约匹配
# ---------------------------------------------------------------------------
def vessel_name_of(value: Any) -> str:
    """把船舶编号或船名统一成船名，方便跨模块比较。"""
    text = str(value or "").strip()
    if not text:
        return ""
    for vessel_row in store.rows("vessel"):
        if str(vessel_row.get("id", "")) == text:
            return str(vessel_row.get("船名", "") or text)
        if str(vessel_row.get("船名", "")) == text:
            return text
    return text


def same_vessel(left: Any, right: Any) -> bool:
    return vessel_name_of(left) == vessel_name_of(right) and bool(vessel_name_of(left))


def charter_for_vessel(vessel: Any, *, signs_only: bool = False) -> dict[str, Any] | None:
    """找到某艘船当前生效的租船合约。

    优先返回已签认且未终止的合约；多条时取退租日期最晚的一条。
    """
    name = vessel_name_of(vessel)
    candidates: list[dict[str, Any]] = []
    for charter_row in store.rows("charter"):
        if not same_vessel(charter_row.get("租用船舶", ""), vessel):
            continue
        if charter_row.get("status") == "已终止":
            continue
        if signs_only and charter_row.get("status") != "已签认":
            continue
        candidates.append(charter_row)
    if not candidates:
        return None

    def lease_end(row: dict[str, Any]) -> datetime:
        return parse_datetime(row.get("退租日期"), end_of_day=True) or datetime.min

    return max(candidates, key=lease_end)


def lease_end_for_vessel(vessel: Any) -> datetime | None:
    charter = charter_for_vessel(vessel, signs_only=True)
    if charter is None:
        return None
    return parse_datetime(charter.get("退租日期"), end_of_day=True)


# ---------------------------------------------------------------------------
# 航段
# ---------------------------------------------------------------------------
def segment_window(segment: dict[str, Any]) -> tuple[datetime | None, datetime | None]:
    start = parse_datetime(segment.get("可租时段起"))
    end = parse_datetime(segment.get("可租时段止"), end_of_day=True)
    return start, end


def segment_return_time(segment: dict[str, Any]) -> datetime | None:
    """预计返航日：优先取“预计返航”，缺省用航段止。"""
    return parse_datetime(
        segment.get("预计返航") or segment.get("可租时段止"), end_of_day=True)


def segment_lease_end(segment: dict[str, Any]) -> datetime | None:
    """航段适用合约的退租时刻；航段若冗余存了退租日期则直接使用。"""
    stored = parse_datetime(segment.get("退租日期"), end_of_day=True)
    if stored is not None:
        return stored
    return lease_end_for_vessel(segment.get("租用船舶"))


def segment_within_lease(segment: dict[str, Any]) -> tuple[bool, str]:
    """预计返航必须不晚于退租时刻，超出租期的航段不能取得正式排期。"""
    lease_end = segment_lease_end(segment)
    if lease_end is None:
        return True, ""
    expected_return = segment_return_time(segment)
    if expected_return is None:
        return True, ""
    if expected_return > lease_end:
        return False, (
            f"预计返航 {format_datetime(expected_return)} 晚于退租时刻 "
            f"{format_datetime(lease_end)}，超出租期的候选不能取得正式排期"
        )
    return True, ""


def segment_credential_valid(segment: dict[str, Any], *, allow_cancel_pending: bool = True) -> tuple[bool, str]:
    """航段当前是否持有仍可用于签认航次的业务凭证。"""
    occupancy = segment.get("占用状态", "")
    credential_status = segment.get("凭证状态", "")
    if occupancy not in OCCUPYING_STATUSES:
        return False, f"航段当前占用状态为「{occupancy or '无'}」，没有可用凭证"
    if credential_status == CREDENTIAL_VALID:
        return True, ""
    if credential_status == CREDENTIAL_CANCEL_PENDING and allow_cancel_pending:
        # 撤销回应还没到时，原凭证仍然有效，持有人可以继续凭它确认航次。
        return True, ""
    return False, f"航段凭证状态为「{credential_status or '无'}」，不能用于签认"


def find_segment(segment_id: Any) -> dict[str, Any] | None:
    try:
        numeric_id = int(str(segment_id).strip())
    except (TypeError, ValueError):
        return None
    return store.find(SEGMENT_MODULE, numeric_id)


def segments_for_voyage(voyage: dict[str, Any]) -> list[dict[str, Any]]:
    """按实际航次检索关联过的可排航段。"""
    voyage_id = str(voyage.get("id", "")).strip()
    credential = str(
        voyage.get("航段凭证") or voyage.get("凭证编号") or voyage.get("可租航段凭证") or ""
    ).strip()
    results: list[dict[str, Any]] = []
    for segment in store.rows(SEGMENT_MODULE):
        if voyage_id and str(segment.get("关联航次", "")).strip() == voyage_id:
            results.append(segment)
            continue
        if credential and str(segment.get("凭证编号", "")).strip() == credential:
            results.append(segment)
    return results


def validate_voyage_segment(voyage: dict[str, Any]) -> tuple[bool, str, dict[str, Any] | None]:
    """航次签认前的凭证核对：船、时段和凭证状态必须与航段一致。

    对于自营船舶（没有租约航段）保持原有可通过逻辑；只要船舶处于租约航段体系，
    就必须带关联航段凭证。
    """
    vessel_field = voyage.get("船舶编号", "")
    chartered_segments = [
        row for row in store.rows(SEGMENT_MODULE)
        if same_vessel(row.get("租用船舶", ""), vessel_field)
    ]
    has_charter = charter_for_vessel(vessel_field, signs_only=True) is not None

    reference = str(
        voyage.get("航段编号") or voyage.get("航段凭证") or voyage.get("凭证编号")
        or voyage.get("可租航段凭证") or ""
    ).strip()
    candidates = segments_for_voyage(voyage)
    if not candidates and reference:
        segment = find_segment(reference)
        if segment is not None:
            candidates = [segment]
        else:
            matched = [
                row for row in store.rows(SEGMENT_MODULE)
                if str(row.get("凭证编号", "")).strip() == reference
            ]
            candidates = matched[:1]

    if not candidates:
        if chartered_segments or has_charter:
            return False, "航次未关联可租航段凭证，不能签认", None
        return True, "", None

    segment = candidates[0]
    ok, msg = segment_credential_valid(segment)
    if not ok:
        return False, f"航段 {segment.get('id')} {msg}", None
    if not same_vessel(segment.get("租用船舶", ""), vessel_field):
        return False, (
            f"航段 {segment.get('id')} 属于船舶 {segment.get('租用船舶')}，"
            f"与实际签认的船舶 {vessel_field} 不一致"
        ), None
    ok, msg = segment_within_lease(segment)
    if not ok:
        return False, f"航段 {segment.get('id')} {msg}", None

    start, end = segment_window(segment)
    if start is None or end is None:
        return False, f"航段 {segment.get('id')} 时段不完整，不能核对出航", None
    for field in ("计划离港", "实际离港", "计划到港", "实际到港"):
        value = str(voyage.get(field) or "").strip()
        if not value:
            continue
        moment = parse_datetime(value)
        if moment is None:
            continue
        if moment < start or moment > end:
            return False, (
                f"航次{field} {format_datetime(moment)} 不在航段 "
                f"{format_datetime(start)} 至 {format_datetime(end)} 内"
            ), None
    return True, "", segment
