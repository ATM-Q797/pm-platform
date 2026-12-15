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
