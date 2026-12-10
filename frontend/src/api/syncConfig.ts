import client from './client'

/** 默认端口常量（评审补修#3：对齐后端 DEFAULT_PORT；协议 §九「默认端口 config 常量声明」） */
export const DEFAULT_SYNC_PORT = 8080

/** 同步配置回显（system_key 脱敏：只回是否已设，永不回明文） */
export interface SyncConfig {
  configured: boolean
  system_host: string
  system_port: number
  platform_id: string
  has_system_key: boolean
  protocol_version: string
  updated_at: string | null
}

export interface SyncConfigUpdate {
  system_host: string
  system_port: number
  platform_id: string
  /** 留空 = 不修改（保留现值） */
  system_key?: string
}

/** 连接测试结果（协议 H1 探活 GET /ping）；连不上是合法阴性结果 */
export interface TestConnectionResult {
  ok: boolean
  protocol_version: string | null
  latency_ms: number | null
  error: string | null
}

export async function getSyncConfig(): Promise<SyncConfig> {
  const { data } = await client.get<SyncConfig>('/sync-config')
  return data
}

export async function updateSyncConfig(payload: SyncConfigUpdate): Promise<SyncConfig> {
  const { data } = await client.put<SyncConfig>('/sync-config', payload)
  return data
}

export async function testConnection(): Promise<TestConnectionResult> {
  const { data } = await client.post<TestConnectionResult>('/sync-config/test')
  return data
}
