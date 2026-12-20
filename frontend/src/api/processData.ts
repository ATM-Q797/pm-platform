import client from './client'

/** 专题主数据回显（P3） */
export interface TopicMaster {
  id: number
  topic_code: string
  display_name: string
  criteria_desc: string
  keywords: string
  exclude_words: string
  senders: string
  enabled: boolean
  created_by: number | null
  created_at: string | null
  updated_at: string | null
}

/** 专题录入载荷（多值字段「｜」分隔——本机 anchor_pool 拆分契约） */
export interface TopicMasterCreate {
  topic_code: string
  display_name: string
  criteria_desc: string
  keywords?: string
  exclude_words?: string
  senders?: string
  enabled?: boolean
}

export async function listTopicMaster(): Promise<TopicMaster[]> {
  const { data } = await client.get<TopicMaster[]>('/process-data/topics/master')
  return data
}

export async function createTopicMaster(payload: TopicMasterCreate): Promise<TopicMaster> {
  const { data } = await client.post<TopicMaster>('/process-data/topics/master', payload)
  return data
}

/** 专题清单批量导入结果（批 专题清单导入导出 · 设计档 §2.1） */
export interface TopicImportRowSkip {
  row: number
  code: string
}

export interface TopicImportRowFail {
  row: number
  reason: string
}

export interface TopicImportResult {
  ok: boolean
  total: number
  created: number
  skipped: number
  failed: number
  skipped_rows: TopicImportRowSkip[]
  failed_rows: TopicImportRowFail[]
}

/** 专题清单导出（设计档 §3.2）：Blob → ObjectURL 落盘下载；失败（403/500）由拦截器 Blob 体
 *  分支产出可读 Error，本 helper 消费 err.message，不自行解析 blob 文本。 */
export async function downloadTopicsCsv(): Promise<void> {
  const resp = await client.get('/process-data/export/topics', { responseType: 'blob' })
  const url = URL.createObjectURL(resp.data as Blob)
  const a = document.createElement('a')
  const d = new Date()
  const today = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
  a.href = url
  a.download = `专题清单-${today}.csv`
  document.body.appendChild(a)
  a.click()
  a.remove()
  URL.revokeObjectURL(url)
}

/** 专题清单批量导入（设计档 §3.3）：FormData 直传——multipart 边界交浏览器，不手工设 Content-Type */
export async function importTopicsCsv(file: File): Promise<TopicImportResult> {
  const form = new FormData()
  form.append('file', file)
  const { data } = await client.post<TopicImportResult>('/process-data/topics/master/import', form)
  return data
}

/** 交付时间线（项目/专题同构；message_ids 按 timeline_day 分组 = 日级决策展开依据） */
export interface DeliveryTimeline {
  timeline_day: string
  timeline_summary: string
  key_owner: string
  mail_subject: string
  message_ids: string[]
  decision?: string | null
  decided_at?: string | null
  decided_by?: string | null
  confirm_status?: string
}

export interface DeliveryProjectCard {
  project_no: string
  project_name: string
  platform_status: string
  current_stage: string
  latest_dynamic: string
  email_count: number
  plan_start: string | null
  plan_end: string | null
  timelines: DeliveryTimeline[]
}

export interface DeliveryTopicCard {
  topic_code: string
  topic_name: string
  latest_dynamic: string
  email_count: number
  confirm_status: string
  timelines: DeliveryTimeline[]
}

export interface ProjectCardsResp {
  batch_id: string
  delivered_at: string
  projects: DeliveryProjectCard[]
}

export interface TopicCardsResp {
  batch_id: string
  delivered_at: string
  topics: DeliveryTopicCard[]
}

export async function listProjectCards(): Promise<ProjectCardsResp> {
  const { data } = await client.get<ProjectCardsResp>('/process-data/projects')
  return data
}

export async function listTopicCards(): Promise<TopicCardsResp> {
  const { data } = await client.get<TopicCardsResp>('/process-data/topics')
  return data
}

/** 日级决策载荷（P5 · 设计 §2.3） */
export interface DecisionPayload {
  target_type: 'project' | 'topic'
  target_code: string
  timeline_day: string
  decision: 'confirm' | 'reject'
}

export async function submitDecision(payload: DecisionPayload): Promise<void> {
  await client.post('/process-data/decisions', payload)
}

/** 决策库（设计 §四）：只含已确认日；卡头带确认人 + 最近确认时间 */
export interface ArchiveProjectCard extends DeliveryProjectCard {
  confirmed_by: string | null
  confirmed_at: string | null
}

export interface ArchiveTopicCard extends DeliveryTopicCard {
  confirmed_by: string | null
  confirmed_at: string | null
}

export interface ArchiveResp {
  batch_id: string
  projects: ArchiveProjectCard[]
  topics: ArchiveTopicCard[]
}

export async function listArchive(): Promise<ArchiveResp> {
  const { data } = await client.get<ArchiveResp>('/process-data/archive')
  return data
}
