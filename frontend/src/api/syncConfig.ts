import client from './client'

/** 默认端口常量（对齐后端 DEFAULT_PORT；本机 config.WEB_PORT 实值 8765——round1#2 双侧同步改） */
export const DEFAULT_SYNC_PORT = 8765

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

/** 握手测试结果（协议 H1→H2 两段链）：两段各自呈现，诊断时一眼定位卡在哪段 */
export interface HandshakeResult {
  ok: boolean
  ping_ok: boolean
  handshake_ok: boolean | null
  pool_version: string | null
  watermarks: { folder: string; last_uid: number; last_sync_at: string }[] | null
  warning: string | null
  error: string | null
  /** 失败段：config / ping / handshake */
  error_stage: string | null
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

export async function testHandshake(): Promise<HandshakeResult> {
  const { data } = await client.post<HandshakeResult>('/sync-config/test/handshake')
  return data
}
