import { useCallback, useEffect, useState } from 'react'
import { Alert, Button, Empty, Select, Space, Tag, Typography } from 'antd'
import { CloudUploadOutlined, LinkOutlined, SyncOutlined } from '@ant-design/icons'
import { listEndpoints, syncSend, type SyncEndpoint, type SyncSendResult } from '../../api/syncEndpoints'

/**
 * 项目汇聚与审核（设计 §二）——P4-pre 数据同步按钮 + 状态条 + 空态。
 * 数据同步 = 组 5 文件包（项目清单/专题清单/决策回推/请求参数/元数据）发本机，
 * 一段回执展示在状态条（批次/新增/变更/删除/警告）。选定实例发包（用户口径②）。
 * 项目卡数据面待 S4 交付端点点亮（设计 §八）；日级决策交互 = P5。
 */
export default function ProjectAggregationTab({ onOpenSyncConfig }: { onOpenSyncConfig: () => void }) {
  const [endpoints, setEndpoints] = useState<SyncEndpoint[]>([])
  const [endpointId, setEndpointId] = useState<number | undefined>(undefined)
  const [sending, setSending] = useState(false)
  const [result, setResult] = useState<SyncSendResult | null>(null)

  const loadEndpoints = useCallback(async () => {
    try {
      const list = await listEndpoints()
      setEndpoints(list)
      setEndpointId((prev) => prev ?? list.find((e) => e.enabled)?.id)
    } catch {
      // 端点列表读不到不阻塞页面——发包时自然报可读原因
    }
  }, [])

  useEffect(() => {
    loadEndpoints()
  }, [loadEndpoints])

  const handleSync = async () => {
    setSending(true)
    setResult(null)
    try {
      setResult(await syncSend(endpointId ? { endpoint_id: endpointId } : {}))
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
          <CloudUploadOutlined /> 组包下发项目/专题主数据到本机，回执见下方状态条
        </Typography.Text>
      </Space>

      {result && (result.ok ? (
        <Alert
          type="success"
          showIcon
          style={{ marginBottom: 16 }}
          message={
            `同步完成 · 批次 ${result.batch_id} · 目标 ${result.endpoint} · ` +
            `新增 ${Number(result.receipt.added ?? 0)} · 变更 ${Number(result.receipt.updated ?? 0)} · 删除 ${Number(result.receipt.deleted ?? 0)}` +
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

      {/* 待审项目卡数据面：S4 交付端点点亮（设计 §八）——本期维持空态 */}
      <Empty
        description="暂无待审数据——点击「数据同步」从邮件提取系统拉取"
        style={{ padding: '40px 0' }}
      >
        <Button type="link" icon={<LinkOutlined />} onClick={onOpenSyncConfig}>未配置对接？前往「对接配置」</Button>
      </Empty>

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
