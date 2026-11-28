/** 租约可排航段接口：检索、可用航段表、保留/撤销/候补/签认与待处理号查询。 */
import { request } from './client'
import type {
  CharterRequestRow,
  LeaseSegmentsResult,
  RequestHistoryResult,
  SegmentActionResult,
  SegmentSearchResult,
} from '@/data/charter-segment'

export type SegmentQuery = {
  航次编号?: string | number
  租用船舶?: string
  合约编号?: string | number
  可租时段起?: string
  可租时段止?: string
  占用状态?: string
  申请方?: string
  包含超期?: boolean
  keyword?: string
}

const ACTION_ERROR = '可租航段操作失败'

function toQuery(params: Record<string, unknown>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue
    search.set(key, String(value))
  }
  return search.toString()
}

export async function searchSegments(filters: SegmentQuery = {}): Promise<SegmentSearchResult> {
  const query = toQuery(filters)
  const response = await request(`/api/charter/segments?${query}`)
  if (!response.ok) throw new Error('可租航段检索失败')
  return await response.json()
}

export async function loadLeaseSegments(
  contractId: number,
  includeOverLease = false,
): Promise<LeaseSegmentsResult> {
  const query = includeOverLease ? '?包含超期=true' : ''
  const response = await request(`/api/charter/contracts/${contractId}/segments${query}`)
  if (!response.ok) throw new Error('租约可用航段读取失败')
  return await response.json()
}

export async function submitSegmentRequest(
  payload: Record<string, unknown>,
): Promise<SegmentActionResult> {
  const response = await request('/api/charter/requests', {
    method: 'POST',
    body: JSON.stringify(payload),
  })
  if (!response.ok) throw new Error(ACTION_ERROR)
  return await response.json()
}

export async function cancelSegmentRequest(
  ticket: string,
  applicant: string,
): Promise<SegmentActionResult> {
  const response = await request(`/api/charter/requests/${encodeURIComponent(ticket)}/cancel`, {
    method: 'POST',
    body: JSON.stringify({ 申请方: applicant }),
  })
  if (!response.ok) throw new Error('撤销请求未送达')
  return await response.json()
}

export async function respondSegmentCancel(
  ticket: string,
  approve: boolean,
  note = '',
): Promise<SegmentActionResult> {
  const response = await request(`/api/charter/requests/${encodeURIComponent(ticket)}/respond`, {
    method: 'POST',
    body: JSON.stringify({ 同意: approve, 备注: note }),
  })
  if (!response.ok) throw new Error('撤销回应未送达')
  return await response.json()
}

export async function signSegmentRequest(
  ticket: string,
  applicant: string,
  voyageId: string | number,
): Promise<SegmentActionResult> {
  const response = await request(`/api/charter/requests/${encodeURIComponent(ticket)}/sign`, {
    method: 'POST',
    body: JSON.stringify({ 申请方: applicant, 航次编号: voyageId }),
  })
  if (!response.ok) throw new Error('航次签认请求未送达')
  return await response.json()
}

export async function expireSegment(segmentId: number, note = ''): Promise<SegmentActionResult> {
  const response = await request(`/api/charter/segments/${segmentId}/expire`, {
    method: 'POST',
    body: JSON.stringify({ 备注: note }),
  })
  if (!response.ok) throw new Error('占用失效操作未送达')
  return await response.json()
}

export async function loadRequestByTicket(
  ticket: string,
  applicant = '',
): Promise<RequestHistoryResult> {
  const query = toQuery({ 申请方: applicant })
  const response = await request(
    `/api/charter/requests/${encodeURIComponent(ticket)}${query ? `?${query}` : ''}`,
  )
  if (!response.ok) throw new Error('待处理号查询失败')
  return await response.json()
}

export async function loadRequestHistory(
  filters: Record<string, string | number> = {},
): Promise<RequestHistoryResult> {
  const query = toQuery(filters)
  const response = await request(`/api/charter/requests?${query}`)
  if (!response.ok) throw new Error('办理结果查询失败')
  return await response.json()
}

export type { CharterRequestRow, SegmentActionResult }
