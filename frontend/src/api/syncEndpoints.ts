import client from './client'

/** 对接端点（P1.5 多标识：一个标识一个 key，类大模型 API KEY 面板） */
export interface SyncEndpoint {
  id: number
  platform_id: string
  system_host: string
  system_port: number
  remark: string
  enabled: boolean
  has_system_key: boolean
  key_tail: string
  created_at: string | null
  updated_at: string | null
  last_handshake_at: string | null
  last_handshake_ok: boolean | null
}

/** 生成/轮换一次性回显（明文仅此一次，关闭后不再显示） */
export interface SyncEndpointKey {
  id: number
  platform_id: string
  system_key: string
  rotated: boolean
}

/** 数据同步发包结果：一段回执原样透传（本机 apply_pack 产出） */
export interface SyncSendResult {
  ok: boolean
  batch_id: string
  endpoint: string
  dry_run: boolean
  receipt: {
    accepted?: boolean
    code?: string
    idempotent?: boolean
    added?: number
    updated?: number
    deleted?: number
    warning?: string
    reason?: string
    [k: string]: unknown
  }
  error?: string | null
  /** P4 接入：S4 交付数据落表摘要（sync_send 拉取 delivery 端点后）；
   *  增量门跳过态（批 #71，用户裁定②「本地无新增则不覆盖重拉」）：skipped=no_new_data + 保留批次号 */
  delivery?: {
    /** 落表计数（跳过态不带这四键——增量门 no_new_data 时后端只回 skipped/reason/kept_batch_id） */
    projects?: number
    project_timelines?: number
    topics?: number
    topic_timelines?: number
    /** 增量门跳过态：no_new_data */
    skipped?: string
    reason?: string
    kept_batch_id?: string
  } | null
  delivery_error?: string | null
}

export async function listEndpoints(): Promise<SyncEndpoint[]> {
  const { data } = await client.get<SyncEndpoint[]>('/sync-endpoints')
  return data
}

export async function createEndpoint(payload: {
  platform_id: string
  system_host: string
  system_port: number
  remark?: string
}): Promise<SyncEndpointKey> {
  const { data } = await client.post<SyncEndpointKey>('/sync-endpoints', payload)
  return data
}

export async function updateEndpoint(id: number, payload: {
  system_host: string
  system_port: number
  remark?: string
  enabled?: boolean
  system_key?: string
}): Promise<SyncEndpoint> {
  const { data } = await client.put<SyncEndpoint>(`/sync-endpoints/${id}`, payload)
  return data
}

export async function rotateKey(id: number): Promise<SyncEndpointKey> {
  const { data } = await client.post<SyncEndpointKey>(`/sync-endpoints/${id}/rotate-key`)
  return data
}

export async function deleteEndpoint(id: number): Promise<void> {
  await client.delete(`/sync-endpoints/${id}`)
}

export interface HandshakeResult {
  ok: boolean
  ping_ok: boolean
  handshake_ok?: boolean | null
  pool_version?: string | null
  error?: string | null
  error_stage?: string | null
}

export async function testHandshake(id: number): Promise<HandshakeResult> {
  const { data } = await client.post<HandshakeResult>(`/sync-endpoints/${id}/test-handshake`)
  return data
}

/** 数据同步发包（P4-pre）：组 5 文件包 → 发本机 /api/platform/sync → 一段回执。
 *  后端在同一请求里串行做「发包 30s + 交付拉取 30s」两次下游调用，本请求超时放宽到 90s。 */
export async function syncSend(payload: { endpoint_id?: number; dry_run?: boolean } = {}): Promise<SyncSendResult> {
  const { data } = await client.post<SyncSendResult>('/process-data/sync-send', payload, { timeout: 90000 })
  return data
}
