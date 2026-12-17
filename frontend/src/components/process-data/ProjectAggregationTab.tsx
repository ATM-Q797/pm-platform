import { useCallback, useEffect, useState } from 'react'
import { Alert, Button, Collapse, Empty, Select, Space, Tag, Typography, message } from 'antd'
import { CloudUploadOutlined, LinkOutlined, SyncOutlined } from '@ant-design/icons'
import { listEndpoints, syncSend, type SyncEndpoint, type SyncSendResult } from '../../api/syncEndpoints'
import { listProjectCards, submitDecision, type DeliveryProjectCard } from '../../api/processData'

/**
 * 项目汇聚与审核（设计 §二 · P4 数据面 + P5 日级决策）：
 * 数据同步 = 组 5 文件包发本机 → 一段回执 → 拉 S4 交付端点（delivery_* 落表）→ 待审项目卡点亮。
 * 日行右侧「确认」「否决」→ 写账本；已决策行换角标；全部日决策完的卡从汇聚页消失。
 */
export default function ProjectAggregationTab({ onOpenSyncConfig }: { onOpenSyncConfig: () => void }) {
  const [endpoints, setEndpoints] = useState<SyncEndpoint[]>([])
  const [endpointId, setEndpointId] = useState<number | undefined>(undefined)
  const [sending, setSending] = useState(false)
  const [result, setResult] = useState<SyncSendResult | null>(null)
  const [cards, setCards] = useState<DeliveryProjectCard[]>([])
  const [deciding, setDeciding] = useState<string | null>(null)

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

  useEffect(() => {
    loadEndpoints()
    loadCards()
  }, [loadEndpoints, loadCards])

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
    setSending(true)
    setResult(null)
    try {
      const r = await syncSend(endpointId ? { endpoint_id: endpointId } : {})
      setResult(r)
      if (r.ok) loadCards()
    } catch (e) {
      setResult({ ok: false, batch_id: '', endpoint: '', dry_run: false, receipt: {}, error: (e as Error).message })
    } finally {
      setSending(false)
    }
  }

  const enabledEndpoints = endpoints.filter((e) => e.enabled)

  return (
    <div>
      {/* 页头：数据同步按钮 + 状态条（设计 §二） */}
      <Space wrap style={{ marginBottom: 12 }}>
        <Button type="primary" icon={<SyncOutlined />} onClick={handleSync} loading={sending}>
          数据同步
        </Button>
        {enabledEndpoints.length > 1 && (
          <Select
            size="small"
            style={{ minWidth: 220 }}
            placeholder="选择发包目标实例"
            value={endpointId}
            onChange={setEndpointId}
            options={enabledEndpoints.map((e) => ({
              value: e.id,
              label: `${e.platform_id}（${e.system_host}:${e.system_port}）`,
            }))}
          />
        )}
        <Typography.Text type="secondary">
          <CloudUploadOutlined /> 组包下发项目/专题主数据到本机，并要求本机用最新清单重算一次后再上传（重算可达分钟级，按钮保持转动）
        </Typography.Text>
      </Space>

      {result && (result.ok ? (
        <Alert
          type={result.delivery?.skipped?.startsWith('compute_') ? 'warning' : 'success'}
          showIcon
          style={{ marginBottom: 16 }}
          message={
            `${result.delivery?.skipped?.startsWith('compute_') ? '包已入档，本次未刷新（未重算不拉交付）' : '同步完成'} · 批次 ${result.batch_id} · 目标 ${result.endpoint} · ` +
            `新增 ${Number(result.receipt.added ?? 0)} · 变更 ${Number(result.receipt.updated ?? 0)} · 删除 ${Number(result.receipt.deleted ?? 0)}` +
            // 批 #73 T1（用户裁定②）：同步必须带重算——未重算则本次不拉交付，读数如实上屏
            (result.receipt.compute?.status === 'done'
              ? ` · 本机已按最新清单重算（线程 ${Number(result.receipt.compute.reads?.threads ?? 0)}）`
              : result.receipt.compute
                ? ` · 本机重算未发生（${result.receipt.compute.status}）`
                : ' · 本机未回显重算读数（版本过旧）') +
            (result.delivery
              ? (result.delivery.skipped
                  ? ` · ${result.delivery.reason || '本地无新增（增量门跳过拉取）'}` +
                    (result.delivery.kept_batch_id ? `（保留批次 ${result.delivery.kept_batch_id}）` : '')
                  : ` · 交付入库 项目 ${result.delivery.projects ?? 0} / 专题 ${result.delivery.topics ?? 0}`)
              : '') +
            (result.receipt.warning ? ` · ⚠ ${result.receipt.warning}` : '')
          }
          description={result.receipt.reason ? String(result.receipt.reason) : undefined}
          closable
        />
      ) : (
        <Alert
          type="error"
          showIcon
          style={{ marginBottom: 16 }}
          message="同步失败"
          description={result.error ?? '未知原因'}
          closable
        />
      ))}

      {result && result.ok && result.delivery_error && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 16 }}
          message="交付数据拉取失败（卡片未刷新）"
          description={result.delivery_error}
          closable
        />
      )}

      {/* 批 #73 T5：本机主数据缺名项目号——不静默，状态条上指名（名称显示已由平台主数据兜住，
          但项目清单缺行本身是需处理的数据缺口） */}
      {result && result.ok && result.delivery?.name_gaps && result.delivery.name_gaps.length > 0 && (
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 16 }}
          message={`本机项目清单缺名：${result.delivery.name_gaps.join('、')}`}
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
