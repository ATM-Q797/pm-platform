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
