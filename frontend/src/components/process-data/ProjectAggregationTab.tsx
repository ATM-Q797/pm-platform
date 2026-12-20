import { useCallback, useEffect, useRef, useState } from 'react'
import { Alert, Button, Collapse, Empty, Progress, Select, Space, Spin, Tag, Typography, message } from 'antd'
import { CloudUploadOutlined, LinkOutlined, SyncOutlined } from '@ant-design/icons'
import { listEndpoints, syncSend, syncJobActive, syncJobStatus, type SyncEndpoint, type SyncJobStatus, type SyncSendAccepted } from '../../api/syncEndpoints'
import { listProjectCards, submitDecision, type DeliveryProjectCard } from '../../api/processData'

/**
 * 项目汇聚与审核（设计 §二 · P4 数据面 + P5 日级决策；批 #87 异步作业化）：
 * 数据同步 = 组 5 文件包发本机受理端点（秒级受理）→ 后台作业运算 → 3s 间隔轮询作业状态
 * （七态进度：受理中/排队中/运算中/拉取中/完成/失败/超时）→ done 才拉交付落库。
 * 日行右侧「确认」「否决」→ 写账本；已决策行换角标；全部日决策完的卡从汇聚页消失。
 * 刷新/重进恢复：挂载查 /sync-jobs/active，活动作业恢复进度视图（US3-4）；
 * active 存在期间按钮禁用（防并发第二作业——排队虽安全但进度视图单槽）。
 */

export default function ProjectAggregationTab({ onOpenSyncConfig }: { onOpenSyncConfig: () => void }) {
  const [endpoints, setEndpoints] = useState<SyncEndpoint[]>([])
  const [endpointId, setEndpointId] = useState<number | undefined>(undefined)
  const [job, setJob] = useState<SyncJobStatus | null>(null)   // 活动作业（轮询驱动或受理即终态）
  const [accepted, setAccepted] = useState<SyncSendAccepted | null>(null)  // 受理即终态形（幂等/旧机快响/失败）
  const [cards, setCards] = useState<DeliveryProjectCard[]>([])
  const [deciding, setDeciding] = useState<string | null>(null)
  const pollTimer = useRef<ReturnType<typeof setTimeout> | null>(null)

  const loadEndpoints = useCallback(async () => {
    try {
      const list = await listEndpoints()
      setEndpoints(list)
      setEndpointId((prev) => prev ?? list.find((e) => e.enabled)?.id)
    } catch {
      // 端点列表读不到不阻塞页面——发包时自然报可读原因
    }
  }, [])

  const loadCards = useCallback(async () => {
    try {
      const resp = await listProjectCards()
      setCards(resp.projects)
    } catch {
      // 卡片读不到不阻塞页面——空态仍可见，同步按钮仍可用
    }
  }, [])

  // 挂载恢复（US3-4）：有活动作业 → 恢复进度视图（轮询循环自会续做）；无 → 空形不打扰
  useEffect(() => {
    loadEndpoints()
    loadCards()
    let cancelled = false
    ;(async () => {
      try {
        const active = await syncJobActive()
        if (!cancelled && active.batch_id && active.status && active.status !== 'done' && active.status !== 'failed') {
          setJob(active)
        }
      } catch {
        // 恢复失败不打扰——按钮可用，用户可重新发起
      }
    })()
    return () => { cancelled = true }
  }, [loadEndpoints, loadCards])

  // 轮询循环（3s 间隔；组件卸载清理——R7 单入口单轮询）
  useEffect(() => {
    if (!job || job.status === 'done' || job.status === 'failed') return
    let cancelled = false
    const tick = async () => {
      try {
        const st = await syncJobStatus(job.batch_id)
        if (cancelled) return
        setJob(st)
        if (st.status === 'done' || st.status === 'failed') {
          loadCards()
          if (st.status === 'done') message.success(st.delivery?.skipped ? (st.delivery.reason || '同步完成') : `同步完成 · 批次 ${st.batch_id}`)
          else message.error(st.error || '同步失败')
          return   // 终态：不再排下一拍
        }
      } catch {
        // 单拍失败不终止轮询（网络瞬态）——下一拍重试
      }
      if (!cancelled) pollTimer.current = setTimeout(tick, 3000)
    }
    pollTimer.current = setTimeout(tick, 3000)
    return () => { cancelled = true; if (pollTimer.current) clearTimeout(pollTimer.current) }
  }, [job?.batch_id, job?.status === 'done' || job?.status === 'failed', loadCards])

  const handleDecision = async (projectNo: string, day: string, decision: 'confirm' | 'reject') => {
    const key = `${projectNo}|${day}|${decision}`
    if (deciding !== null) return
    setDeciding(key)
    try {
      await submitDecision({ target_type: 'project', target_code: projectNo, timeline_day: day, decision })
      message.success(decision === 'confirm' ? '已确认 —— 该日转入决策库' : '已否决 —— 该日已清除')
      loadCards()
    } catch (e) {
      message.error((e as Error).message)
    } finally {
      setDeciding(null)
    }
  }

  const handleSync = async () => {
    setAccepted(null)
    try {
      const r = await syncSend(endpointId ? { endpoint_id: endpointId } : {})
      if (r.status === 'accepted') {
        // 新包受理：立即造首拍轮询形（label 由挂载 effect 的循环驱动）
        setJob({ batch_id: r.batch_id, status: 'accepted', phase: '', label: '已受理', elapsed: 0,
                 receipt: r.receipt, compute_reads: {}, delivery: null, delivery_error: null, error: null, finalized_at: null })
      } else {
        // 受理即终态（幂等回放 accept_no_job / 旧机快响内联收尾 / 受理失败）——单一代码路径呈现
        setAccepted(r)
        if (r.ok) loadCards()
      }
    } catch (e) {
      setAccepted({ ok: false, batch_id: '', endpoint: '', status: 'failed', dry_run: false, receipt: {}, error: (e as Error).message })
    }
  }

  // active 作业存在期间禁再点（R7：排队虽安全但进度视图单槽）
  const sending = !!job && job.status !== 'done' && job.status !== 'failed'
  const enabledEndpoints = endpoints.filter((e) => e.enabled)

  // 完成态摘要（与现行 Alert 等价：回执计数 + delivery 计数/跳过态 + 重算读数）
  const doneJob = job && (job.status === 'done' || job.status === 'failed') ? job : null

  return (
    <div>
      {/* 页头：数据同步按钮 + 状态条（设计 §二） */}
      <Space wrap style={{ marginBottom: 12 }}>
        <Button type="primary" icon={<SyncOutlined />} onClick={handleSync} disabled={sending}>
          数据同步
        </Button>
        {enabledEndpoints.length > 1 && (
          <Select
            size="small"
            style={{ minWidth: 220 }}
            placeholder="选择发包目标实例"
            value={endpointId}
            onChange={setEndpointId}
            disabled={sending}
            options={enabledEndpoints.map((e) => ({
              value: e.id,
              label: `${e.platform_id}（${e.system_host}:${e.system_port}）`,
            }))}
          />
        )}
        <Typography.Text type="secondary">
          <CloudUploadOutlined /> 组包下发项目/专题主数据到本机，本机受理后后台重算（本机用最新清单重算后再上传），全过程进度实时可见
        </Typography.Text>
      </Space>

      {/* 七态进度面（批 #87 §3.4）：每态带 elapsed 秒数与 batch_id */}
      {job && (
        <Alert
          type={doneJob ? (doneJob.status === 'failed' ? 'error' : (doneJob.delivery?.skipped?.startsWith('compute_') ? 'warning' : 'success')) : 'info'}
          showIcon={!!doneJob}
          icon={!doneJob ? <Spin size="small" /> : undefined}
          style={{ marginBottom: 16 }}
          message={
            `${job.label} · 批次 ${job.batch_id} · 已进行 ${job.elapsed}s`
          }
          description={
            doneJob ? (
              <>
                {`新增 ${Number(doneJob.receipt.added ?? 0)} · 变更 ${Number(doneJob.receipt.updated ?? 0)} · 删除 ${Number(doneJob.receipt.deleted ?? 0)}`}
                {(doneJob.compute_reads?.reads as Record<string, unknown> | undefined)?.threads !== undefined &&
                  ` · 本机已按最新清单重算（线程 ${Number((doneJob.compute_reads.reads as Record<string, unknown>).threads ?? 0)}）`}
                {doneJob.delivery
                  ? (doneJob.delivery.skipped
                      ? ` · ${doneJob.delivery.reason || '本地无新增（增量门跳过拉取）'}` +
                        (doneJob.delivery.kept_batch_id ? `（保留批次 ${doneJob.delivery.kept_batch_id}）` : '')
                      : ` · 交付入库 项目 ${doneJob.delivery.projects ?? 0} / 专题 ${doneJob.delivery.topics ?? 0}`)
                  : ''}
                {doneJob.receipt.warning ? ` · ⚠ ${doneJob.receipt.warning}` : ''}
                {doneJob.status === 'failed' ? <div>{doneJob.error}</div> : null}
              </>
            ) : (
              <Progress
                percent={job.status === 'pulling' ? 90 : job.status === 'accepted' ? (job.phase === 'queued' ? 15 : 50) : 5}
                size="small"
                status={job.status === 'pulling' ? 'active' : undefined}
                showInfo={false}
              />
            )
          }
          closable={!!doneJob}
          onClose={() => setJob(null)}
        />
      )}

      {/* 受理即终态形（幂等回放/旧机快响内联收尾/受理失败）——契约单形，呈现与轮询终态一致 */}
      {accepted && (accepted.status === 'failed' ? (
        <Alert type="error" showIcon style={{ marginBottom: 16 }}
               message="同步失败"
               description={accepted.error ?? '未知原因'}
               closable onClose={() => setAccepted(null)} />
      ) : (
        <Alert
          type={accepted.delivery?.skipped?.startsWith('compute_') ? 'warning' : 'success'}
          showIcon
          style={{ marginBottom: 16 }}
          message={
            `${accepted.delivery?.skipped?.startsWith('compute_') ? '包已入档，本次未刷新（未重算不拉交付）' : '同步完成'} · 批次 ${accepted.batch_id} · 目标 ${accepted.endpoint} · ` +
            `新增 ${Number(accepted.receipt.added ?? 0)} · 变更 ${Number(accepted.receipt.updated ?? 0)} · 删除 ${Number(accepted.receipt.deleted ?? 0)}` +
            (accepted.delivery
              ? (accepted.delivery.skipped
                  ? ` · ${accepted.delivery.reason || '本地无新增（增量门跳过拉取）'}` +
                    (accepted.delivery.kept_batch_id ? `（保留批次 ${accepted.delivery.kept_batch_id}）` : '')
                  : ` · 交付入库 项目 ${accepted.delivery.projects ?? 0} / 专题 ${accepted.delivery.topics ?? 0}`)
              : '') +
            (accepted.receipt.warning ? ` · ⚠ ${accepted.receipt.warning}` : '')
          }
          description={accepted.receipt.reason ? String(accepted.receipt.reason) : undefined}
          closable
          onClose={() => setAccepted(null)}
        />
      ))}

      {/* 交付拉取失败（pulling 态可重拉面）——下一拍轮询自动重入重拉 */}
      {doneJob === null && job?.status === 'pulling' && job.delivery_error && (
        <Alert type="warning" showIcon style={{ marginBottom: 16 }}
               message="交付数据拉取失败（下一拍自动重试）" description={job.delivery_error} />
      )}
      {accepted && accepted.ok && accepted.delivery_error && (
        <Alert type="warning" showIcon style={{ marginBottom: 16 }}
               message="交付数据拉取失败（卡片未刷新）" description={accepted.delivery_error} closable />
      )}

      {/* 本机主数据缺名项目号——不静默，状态条上指名（#73 T5 口径平移） */}
      {((doneJob?.delivery?.name_gaps?.length ?? 0) > 0 || (accepted?.delivery?.name_gaps?.length ?? 0) > 0) && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 16 }}
          message={`本机项目清单缺名：${(doneJob?.delivery?.name_gaps ?? accepted?.delivery?.name_gaps ?? []).join('、')}`}
          description="这些项目有挂接有过程日，但本机项目清单查不到名称行（卡片名称已改取平台项目主数据）。请核对平台项目清单是否含该号，同步一次即随包下发。"
          closable
        />
      )}

      {/* 待审项目卡数据面（P4 点亮） */}
      {cards.length === 0 ? (
        <Empty
          description="暂无待审数据——点击「数据同步」从邮件提取系统拉取"
          style={{ padding: '40px 0' }}
        >
          <Button type="link" icon={<LinkOutlined />} onClick={onOpenSyncConfig}>未配置对接？前往「对接配置」</Button>
        </Empty>
      ) : (
        <Collapse
          items={cards.map((p) => ({
            key: p.project_no,
            label: (
              <Space wrap>
                <strong>{p.project_no}</strong>
                <span>{p.project_name}</span>
                {p.platform_status && <Tag color="blue">{p.platform_status}</Tag>}
                <span>当前阶段：{p.current_stage || '—'}</span>
                <span>{p.email_count} 封</span>
                {(p.plan_start || p.plan_end) && (
                  <span>计划 {p.plan_start ?? '—'} ~ {p.plan_end ?? '—'}</span>
                )}
              </Space>
            ),
            children: (
              <div>
                <div style={{ marginBottom: 8 }}>最新动态：{p.latest_dynamic || '—'}</div>
                {p.timelines.length === 0 ? (
                  <Typography.Text type="secondary">暂无时间线</Typography.Text>
                ) : (
                  p.timelines.map((t) => (
                    <div
                      key={t.timeline_day}
                      style={{
                        borderTop: '1px solid var(--glass-border, #eee)', padding: '6px 0',
                        display: 'flex', justifyContent: 'space-between', gap: 12, alignItems: 'flex-start',
                      }}
                    >
                      <div>
                        <Space wrap>
                          <Tag>{t.timeline_day}</Tag>
                          <span>{t.timeline_summary || '—'}</span>
                        </Space>
                        <div style={{ color: 'var(--text-secondary, #888)' }}>
                          {t.key_owner ? `关键人：${t.key_owner}` : ''}
                          {t.mail_subject ? ` ｜ 主题：${t.mail_subject}` : ''}
                        </div>
                      </div>
                      <div style={{ whiteSpace: 'nowrap' }}>
                        {t.decision === 'confirm' ? (
                          <Tag color="success">
                            已确认 ✓ → 决策库{t.decided_by ? ` · ${t.decided_by}` : ''}
                            {t.decided_at ? ` ${t.decided_at.replace('T', ' ').slice(0, 16)}` : ''}
                          </Tag>
                        ) : t.decision === 'reject' ? (
                          <Tag color="error">
                            已否决 ✕ 已清除{t.decided_by ? ` · ${t.decided_by}` : ''}
                            {t.decided_at ? ` ${t.decided_at.replace('T', ' ').slice(0, 16)}` : ''}
                          </Tag>
                        ) : (
                          <Space>
                            <Button size="small" type="primary"
                              loading={deciding === `${p.project_no}|${t.timeline_day}|confirm`}
                              disabled={deciding !== null}
                              onClick={(e) => { e.stopPropagation(); handleDecision(p.project_no, t.timeline_day, 'confirm') }}>
                              确认
                            </Button>
                            <Button size="small" danger
                              loading={deciding === `${p.project_no}|${t.timeline_day}|reject`}
                              disabled={deciding !== null}
                              onClick={(e) => { e.stopPropagation(); handleDecision(p.project_no, t.timeline_day, 'reject') }}>
                              否决
                            </Button>
                          </Space>
                        )}
                      </div>
                    </div>
                  ))
                )}
              </div>
            ),
          }))}
        />
      )}

      {enabledEndpoints.length === 0 && (
        <Alert
          type="info"
          showIcon
          style={{ marginTop: 16 }}
          message="还没有启用的对接实例"
          description={<span>点 <Tag color="blue">对接配置</Tag> 新建标识（平台生成密钥）→ 在本机登记同一 platform_id 与密钥 → 即可发包。</span>}
        />
      )}
    </div>
  )
}
