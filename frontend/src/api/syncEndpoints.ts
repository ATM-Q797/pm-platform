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

/** 受理契约（批 #87 §3.4）：sync-send 受理段返回——链上不再有覆盖运算时长的等待窗。
 *  ok+status=accepted → 前端进入轮询循环（syncJobStatus，3s 间隔）；done/failed 即终态
 *  （幂等回放 accept_no_job / 旧机快响内联收尾 / 受理超时·拒收即终态形），呈现同一终态。 */
export interface SyncSendAccepted {
  ok: boolean
  batch_id: string
  endpoint: string
  status: 'accepted' | 'failed' | 'done' | 'dry_run' | 'pulling'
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
    /** 批 #87 起新包受理面不回 compute（受理不运算）——旧机快响/幂等回放形由作业面承载 */
    compute?: { status?: string; reason?: string; reads?: Record<string, unknown> }
    [k: string]: unknown
  }
  error?: string | null
  /** 受理即终态形携内联收尾摘要（幂等回放/旧机快响）——完成态呈现与现行等价（§3.4） */
  delivery?: {
    projects?: number
    project_timelines?: number
    topics?: number
    topic_timelines?: number
    skipped?: string
    reason?: string
    kept_batch_id?: string
    name_gaps?: string[]
  } | null
  delivery_error?: string | null
}

/** 轮询回执形（批 #87 §3.3/§3.4）：GET /sync-jobs/{batch_id} 与 /sync-jobs/active。
 *  每态带 elapsed 秒数与 batch_id；label = 七态进度标签句（后端直出，前端直接呈现）。 */
export interface SyncJobStatus {
  batch_id: string
  status: 'sending' | 'accepted' | 'pulling' | 'done' | 'failed' | ''
  phase: '' | 'queued' | 'running'
  label: string
  elapsed: number
  receipt: {
    added?: number
    updated?: number
    deleted?: number
    warning?: string
    reason?: string
    [k: string]: unknown
  }
  compute_reads: {
    reads?: Record<string, unknown>
    source_fingerprint?: string
    [k: string]: unknown
  }
  delivery?: {
    projects?: number
    project_timelines?: number
    topics?: number
    topic_timelines?: number
    skipped?: string
    reason?: string
    kept_batch_id?: string
    name_gaps?: string[]
  } | null
  delivery_error?: string | null
  error?: string | null
  finalized_at?: string | null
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

/** 数据同步发包·受理段（批 #87）：组 5 文件包 → 发本机受理端点（受理预算 60s）→ 秒级回
 *  受理契约（accepted + batch_id）或终态（幂等回放/旧机快响/受理失败）。运算在本机后台作业
 *  执行——本请求不等待运算（链上无覆盖运算时长的窗，AC8）。
 *  超时窗回落（AC8）：720s → 95s（承载受理 60s + 网络余量；95 > nginx 全局 90s）。 */
export async function syncSend(payload: { endpoint_id?: number; dry_run?: boolean } = {}): Promise<SyncSendAccepted> {
  const { data } = await client.post<SyncSendAccepted>('/process-data/sync-send', payload, { timeout: 95000 })
  return data
}

/** 作业状态轮询（批 #87）：3s 间隔驱动，单请求超时 110s（< nginx 轮询专窗 120s）。
 *  每拍经平台后端代理查本机作业状态（system_key 不出后端——US2-2）。 */
export async function syncJobStatus(batchId: string): Promise<SyncJobStatus> {
  const { data } = await client.get<SyncJobStatus>(`/process-data/sync-jobs/${batchId}`, { timeout: 110000 })
  return data
}

/** 挂载恢复（US3-4）：最新一条非终态作业行（无则空形）——刷新/重进后恢复进度视图。 */
export async function syncJobActive(): Promise<SyncJobStatus> {
  const { data } = await client.get<SyncJobStatus>('/process-data/sync-jobs/active', { timeout: 110000 })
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
