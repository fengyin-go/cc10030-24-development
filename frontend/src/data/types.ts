/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
}

export type CharterSegment = {
  id: number
  status: string
  租用船舶: string
  合约编号: number | string
  可租时段起: string
  可租时段止: string
  预计返航: string
  退租日期: string
  占用状态: string
  凭证编号: string
  凭证状态: string
  申请方: string
  关联航次: number | string
  备注说明?: string
  超出租期?: string
  可排期?: string
  租期校验?: string
  可签认人?: string
  凭证是否有效?: string
  可办状态?: string
  相交占用?: string
  不可用原因?: string
  原办理结果?: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
