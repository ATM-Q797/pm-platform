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
    /** 批 #73 T1：同步触发运算读数（done/busy/error/skipped）——非 done 时后端不拉交付 */
    compute?: { status?: string; reason?: string; reads?: Record<string, unknown> }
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
    /** 增量门跳过态：no_new_data；批 #73 未重算态：compute_busy / compute_error / compute_missing */
    skipped?: string
    reason?: string
    kept_batch_id?: string
    /** 批 #73 T5：本机主数据缺名的项目号（随落表摘要上浮，状态条呈现不静默） */
    name_gaps?: string[]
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
 *  批 #73 T1（用户裁定②）：本机收包链现在串联「重建主数据 → 裁定 → 增量重算」，
 *  后端串行链预算 = 发包 600s（SYNC_COMPUTE_TIMEOUT，重算分钟级）+ 交付拉取 30s + ACK 30s = 660s；
 *  本请求超时取 720s（链预算 + 60s slack；反代部署面同步抬窗，nginx proxy_read_timeout 700s /
 *  gunicorn WORKER_TIMEOUT 720，#73 评审 #1/#9），重算期间按钮保持 loading。 */
export async function syncSend(payload: { endpoint_id?: number; dry_run?: boolean } = {}): Promise<SyncSendResult> {
  const { data } = await client.post<SyncSendResult>('/process-data/sync-send', payload, { timeout: 720000 })
  return data
}

/** 数据回填下发结果（#74 B1/B4）：本机 handle_backfill 一段回执透传。
 *  ok=false 时 error 为可读原因（无交付数据/拒收/超时）；pack = 本次下发的真值包计数。
 *  dry_run：#75 round-5 #2 预检位（组包判定零 POST）；UI 不暴露该键，仅 API/脚本面（round-6 #6）。 */
export interface BackfillSendResult {
  ok: boolean
  endpoint: string
  dry_run?: boolean
  pack?: { projects: number; topics: number; source_batch: string; batch_count?: number; skipped_rejected?: number }
  receipt?: { accepted?: boolean; code?: string; reason?: string; staged?: boolean; path?: string; [k: string]: unknown }
  error?: string | null
}

/** 数据回填（#74，用户 2026-12-17 指令）：取平台当前真值 → POST 本机落暂存（不触发本机运算，
 *  物化由本机操作台「数据回填」按钮完成），60s 后端超时 + 30s 余量。
 *  dry_run（#75 round-5 #2 兑现、#76 round-8 #8 补类型）：组包预检（平台两道拒发门同判；
 *  本机接收面终门按可物化尺另判，预检通过不保证放行，#77 R1 #5）、零 POST 不碰本机暂存
 *  ——后端 SyncSendRequest 已支持，UI 按钮不传，脚本/调试面可用。 */
export async function backfillSend(payload: { endpoint_id?: number; dry_run?: boolean } = {}): Promise<BackfillSendResult> {
  const { data } = await client.post<BackfillSendResult>('/process-data/backfill-send', payload, { timeout: 90000 })
  return data
}
