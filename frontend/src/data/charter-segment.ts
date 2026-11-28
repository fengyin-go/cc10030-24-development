/** 租约可排航段的数据类型：与后端 /api/charter 返回结构保持一致。 */
import type { CharterSegment } from './types'

export type { CharterSegment }

export type CharterRequestRow = {
  id: number
  status: string
  待处理号: string
  请求类型: string
  申请方: string
  航段编号: number
  航段凭证: string
  排队序号: number
  可签认人: string
  原待处理号: string
  办理结果: string
  提交时间: string
  航段时段?: string
  航段占用状态?: string
  航段凭证状态?: string
  凭证是否有效?: string
  不能签认原因?: string
  查询方?: string
  查询方能否签认?: string
  原航段可办事项?: string
}

export type SegmentSearchResult = {
  ok: boolean
  items: CharterSegment[]
  total: number
  申请方: string
}

export type LeaseSegmentsResult = {
  ok: boolean
  message: string
  合约编号: number
  退租日期: string
  items: CharterSegment[]
  filtered: CharterSegment[]
  total: number
}

export type SegmentActionResult = {
  ok: boolean
  message: string
  待处理号: string | null
  request: CharterRequestRow | null
  segment: CharterSegment | null
}

export type RequestHistoryResult = {
  ok: boolean
  message?: string
  items: CharterRequestRow[]
  total: number
  item?: CharterRequestRow
}
