"""租船合约专用接口：可租航段检索、租约可用航段表与航段使用请求办理。

这些接口比通用资源路由多带一层业务校验（租期、占用、凭证），
所以单独挂在 /api/charter 下，由 CharterService 统一处理。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from app.schemas import CharterRequestPayload, CharterSegmentQuery
from app.services import service_for
from app.services.charter import CharterService

router = APIRouter(prefix="/api/charter", tags=["租船合约·可租航段"])


def charter_service() -> CharterService:
    service = service_for("charter")
    assert isinstance(service, CharterService)
    return service


@router.get("/segments")
def search_segments(
    request: Request,
    voyage_id: str | int | None = Query(default=None, alias="航次编号"),
    vessel: str | None = Query(default=None, alias="租用船舶"),
    contract_id: str | int | None = Query(default=None, alias="合约编号"),
    segment_id: str | int | None = Query(default=None, alias="航段编号"),
    date_from: str | None = Query(default=None, alias="可租时段起"),
    date_to: str | None = Query(default=None, alias="可租时段止"),
    occupancy: str | None = Query(default=None, alias="占用状态"),
    applicant: str | None = Query(default=None, alias="申请方"),
    include_over_lease: bool = Query(default=False, alias="包含超期"),
    keyword: str | None = Query(default=None),
) -> dict[str, Any]:
    """检索可排航段及占用状态；可按实际航次编号反查已关联的航段。"""
    params: dict[str, Any] = {
        "航次编号": voyage_id,
        "租用船舶": vessel,
        "合约编号": contract_id,
        "航段编号": segment_id,
        "可租时段起": date_from,
        "可租时段止": date_to,
        "占用状态": occupancy,
        "申请方": applicant,
        "包含超期": include_over_lease,
        "keyword": keyword,
    }
    # 允许调用方额外带通用筛选项（例如原航段日期、原占用状态）。
    for key, value in request.query_params.items():
        params.setdefault(key, value)
    return charter_service().search(params)


@router.post("/segments/search")
def search_segments_post(payload: CharterSegmentQuery) -> dict[str, Any]:
    """检索的 POST 形式，便于一次带多个筛选条件。"""
    return charter_service().search(payload.model_dump(exclude_none=True))


@router.get("/contracts/{entry_id}/segments")
def lease_segments(
    entry_id: int,
    include_over_lease: bool = Query(default=False, alias="包含超期"),
) -> dict[str, Any]:
    """合约页的租约可用航段表：默认按预计返航日筛掉晚于退租日的候选。"""
    return charter_service().lease_segments(entry_id, include_over_lease=include_over_lease)


@router.get("/requests")
def list_requests(
    ticket: str | None = Query(default=None, alias="待处理号"),
    applicant: str | None = Query(default=None, alias="申请方"),
    segment_id: str | int | None = Query(default=None, alias="航段编号"),
    status: str | None = Query(default=None, alias="状态"),
) -> dict[str, Any]:
    """按待处理号 / 申请方 / 航段查询保留、候补、撤销与签认的办理结果。"""
    return charter_service().request_history(
        ticket=ticket, applicant=applicant, segment_id=segment_id, status=status)


@router.get("/requests/{ticket}")
def query_request(ticket: str, applicant: str | None = Query(default=None, alias="申请方")) -> dict[str, Any]:
    """按待处理号查询办理结果，并明确当前可凭凭证签认的主体。"""
    return charter_service().query_ticket(ticket, applicant or "")


@router.post("/requests")
def submit_request(payload: CharterRequestPayload) -> dict[str, Any]:
    """提交保留或签认请求；原航段被占用时自动进入候补。"""
    return charter_service().submit(payload.model_dump(exclude_none=True))


@router.post("/requests/{ticket}/cancel")
def cancel_request(ticket: str, payload: CharterRequestPayload) -> dict[str, Any]:
    """发起撤销：尚未兑现时只进入撤销处理中，原凭证继续有效。"""
    data = payload.model_dump(exclude_none=True)
    data["待处理号"] = ticket
    return charter_service().cancel(data)


@router.post("/requests/{ticket}/respond")
def respond_cancel(ticket: str, payload: CharterRequestPayload) -> dict[str, Any]:
    """调度回应撤销；同意后释放占用并由最早候补接续。"""
    data = payload.model_dump(exclude_none=True)
    data["待处理号"] = ticket
    return charter_service().respond(data)


@router.post("/requests/{ticket}/sign")
def sign_request(ticket: str, payload: CharterRequestPayload) -> dict[str, Any]:
    """凭仍有效的业务凭证办理航次签认，核对实际船和时段。"""
    data = payload.model_dump(exclude_none=True)
    data["待处理号"] = ticket
    return charter_service().sign(data)


@router.post("/segments/{segment_id}/expire")
def expire_segment(segment_id: int, payload: CharterRequestPayload | None = None) -> dict[str, Any]:
    """把航段占用标记为失效；原候补仍可按待处理号查询。"""
    data = payload.model_dump(exclude_none=True) if payload else {}
    data["航段编号"] = segment_id
    return charter_service().expire(data)
