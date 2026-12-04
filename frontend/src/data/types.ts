/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
}

export type ActionInput = {
  /** 提交给动作接口的 values 键名 */
  field: string
  label: string
  placeholder?: string
  /** 为空时用当前行的同名字段或该默认值 */
  rowField?: string
  defaultValue?: string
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
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
  /** 执行动作前需要填写的字段 */
  actionInputs?: Record<string, ActionInput[]>
  /** 详情面板额外展示的落档字段（依据单、采信界线等） */
  detailFields?: string[]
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
  entry?: Record<string, unknown> | null
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
