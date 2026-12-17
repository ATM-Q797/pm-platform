import { useCallback, useEffect, useState } from 'react'
import {
  Alert, Button, Card, Form, Input, InputNumber, Modal, Popconfirm, Space, Switch, Table, Tag, Tooltip, Typography, message,
} from 'antd'
import { ApiOutlined, CloudDownloadOutlined, KeyOutlined, PlusOutlined, ReloadOutlined } from '@ant-design/icons'
import {
  backfillSend, createEndpoint, deleteEndpoint, listEndpoints, rotateKey, testHandshake, updateEndpoint,
  type BackfillSendResult, type HandshakeResult, type SyncEndpoint, type SyncEndpointKey,
} from '../api/syncEndpoints'

/**
 * 对接配置（P1.5 多标识管理，类大模型 API KEY 面板）：
 * 每个对接实例一行——自定义 platform_id + 平台生成 key（一标识一 key）+ 本机地址。
 * key 明文仅生成/轮换时一次性展示；列表只显尾 4 位。权限：仅 admin（/process-data 路由守卫同款）。
 * 依据 docs/平台对接协议.md §一 登记 / §二 握手（H1→H2）。
 */
export default function SyncConfigTab() {
  const [rows, setRows] = useState<SyncEndpoint[]>([])
  const [loading, setLoading] = useState(false)
  const [modalOpen, setModalOpen] = useState(false)
  const [editing, setEditing] = useState<SyncEndpoint | null>(null)
  const [saving, setSaving] = useState(false)
  const [testingId, setTestingId] = useState<number | null>(null)
  const [keyOnce, setKeyOnce] = useState<SyncEndpointKey | null>(null)
  const [testResult, setTestResult] = useState<{ id: number; r: HandshakeResult } | null>(null)
  // 批 #74 B4（评审 round-2 #1：单值态会互踩 loading/结果）：按行在途集合 + 按行结果回显
  const [backfilling, setBackfilling] = useState<Record<number, boolean>>({})
  const [backfillResults, setBackfillResults] = useState<Record<number, BackfillSendResult>>({})
  const [form] = Form.useForm()

  const load = useCallback(async () => {
    setLoading(true)
    try {
      setRows(await listEndpoints())
    } catch (e) {
      message.error((e as Error).message)
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const openCreate = () => {
    setEditing(null)
    form.resetFields()
    form.setFieldsValue({ system_port: 8765 })
    setModalOpen(true)
  }

  const openEdit = (row: SyncEndpoint) => {
    setEditing(row)
    form.setFieldsValue({
      platform_id: row.platform_id,
      system_host: row.system_host,
      system_port: row.system_port,
      remark: row.remark,
    })
    setModalOpen(true)
  }

  const handleSave = async () => {
    let values
    try {
      values = await form.validateFields()
    } catch {
      return
    }
    setSaving(true)
    try {
      if (editing) {
        await updateEndpoint(editing.id, {
          system_host: values.system_host,
          system_port: values.system_port,
          remark: values.remark ?? '',
          enabled: editing.enabled,
        })
        message.success('端点已更新')
        setModalOpen(false)
        load()
      } else {
        const key = await createEndpoint({
          platform_id: values.platform_id,
          system_host: values.system_host,
          system_port: values.system_port,
          remark: values.remark ?? '',
        })
        setModalOpen(false)
        setKeyOnce(key) // 明文仅此一次
        load()
      }
    } catch (e) {
      message.error((e as Error).message) // 409 重复标识等后端可读原因
    } finally {
      setSaving(false)
    }
  }

  const handleRotate = async (row: SyncEndpoint) => {
    try {
      const key = await rotateKey(row.id)
      setKeyOnce(key)
      load()
    } catch (e) {
      message.error((e as Error).message)
    }
  }

  const handleTest = async (row: SyncEndpoint) => {
    setTestingId(row.id)
    setTestResult(null)
    try {
      const r = await testHandshake(row.id)
      setTestResult({ id: row.id, r })
    } catch (e) {
      setTestResult({ id: row.id, r: { ok: false, ping_ok: false, error: (e as Error).message } })
    } finally {
      setTestingId(null)
    }
  }

  const handleBackfill = async (row: SyncEndpoint) => {
    setBackfilling((m) => ({ ...m, [row.id]: true }))
    setBackfillResults((m) => { const n = { ...m }; delete n[row.id]; return n })
    try {
      const r = await backfillSend({ endpoint_id: row.id })
      setBackfillResults((m) => ({ ...m, [row.id]: r }))
      if (r.ok) message.success(`已下发回填数据到 ${r.endpoint}——到本机操作台点「数据回填」物化生效`)
      else message.error(r.error || '回填下发失败')
    } catch (e) {
      setBackfillResults((m) => ({ ...m, [row.id]: { ok: false, endpoint: row.platform_id, error: (e as Error).message } }))
    } finally {
      setBackfilling((m) => { const n = { ...m }; delete n[row.id]; return n })
    }
  }

  const toggleEnabled = async (row: SyncEndpoint, enabled: boolean) => {
    try {
      await updateEndpoint(row.id, {
        system_host: row.system_host,
        system_port: row.system_port,
        remark: row.remark,
        enabled,
      })
      load()
    } catch (e) {
      message.error((e as Error).message)
    }
  }

  return (
    <Card title="对接配置 · 标识与密钥管理" loading={loading} style={{ width: '100%' }}>
      <Typography.Paragraph type="secondary" style={{ marginBottom: 12 }}>
        每个对接实例（一位管理员的本机邮件提取系统）一个标识：platform_id 自定义，密钥由平台生成，
        一标识一密钥。密钥明文仅生成/轮换时显示一次，请立即复制到本机登记；列表只显示尾 4 位。
      </Typography.Paragraph>
      <Space wrap style={{ marginBottom: 12 }}>
        <Button type="primary" icon={<PlusOutlined />} onClick={openCreate}>新增标识</Button>
        <Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>
      </Space>

      <Table
        rowKey="id"
        size="small"
        dataSource={rows}
        pagination={false}
        locale={{ emptyText: '尚无对接标识——点「新增标识」创建第一个' }}
        columns={[
          { title: 'platform_id', dataIndex: 'platform_id', render: (v: string) => <Tag color="blue">{v}</Tag> },
          { title: '备注', dataIndex: 'remark', render: (v: string) => v || '—' },
          {
            title: '本机地址',
            render: (_, r) => `${r.system_host}:${r.system_port}`,
          },
          {
            title: '密钥',
            render: (_, r) => (r.has_system_key ? <Typography.Text code>{r.key_tail}</Typography.Text> : <Tag>未设置</Tag>),
          },
          {
            title: '最近握手',
            render: (_, r) => {
              if (r.last_handshake_at == null) return <Tag>从未测试</Tag>
              const ts = r.last_handshake_at.slice(5, 16).replace('T', ' ') // ISO 串 T 分隔符不裸露（round-2 #4）
              return r.last_handshake_ok
                ? <Tag color="green">成功 {ts}</Tag>
                : <Tag color="red">失败 {ts}</Tag>
            },
          },
          {
            title: '启用',
            render: (_, r) => <Switch size="small" checked={r.enabled} onChange={(v) => toggleEnabled(r, v)} />,
          },
          {
            title: '操作',
            render: (_, r) => (
              <Space wrap>
                <Button size="small" icon={<ApiOutlined />} loading={testingId === r.id} onClick={() => handleTest(r)}>测试</Button>
                {/* 评审 round-1 #8：disabled 按钮不触发原生 title——Tooltip 包 span 让停用原因可见 */}
                <Tooltip title={r.enabled
                  ? '把平台当前真值（项目/专题卡 + 逐日摘要，被否决日已剔除）下发到本机暂存，供本机误重置后恢复'
                  : '端点已停用——启用该实例后方可回填'}>
                  <span style={{ display: 'inline-block' }}>
                    <Button size="small" icon={<CloudDownloadOutlined />} loading={!!backfilling[r.id]}
                      disabled={!r.enabled} onClick={() => handleBackfill(r)}>数据回填</Button>
                  </span>
                </Tooltip>
                <Button size="small" onClick={() => openEdit(r)}>编辑</Button>
                <Button size="small" icon={<KeyOutlined />} onClick={() => handleRotate(r)}>轮换密钥</Button>
                <Popconfirm
                  title={`删除标识 ${r.platform_id}？本机侧登记将失效`}
                  onConfirm={async () => {
                    try { await deleteEndpoint(r.id); load() } catch (e) { message.error((e as Error).message) }
                  }}
                >
                  <Button size="small" danger>删除</Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />

      {testResult && (
        <Alert
          style={{ marginTop: 12 }}
          type={testResult.r.ok ? 'success' : 'error'}
          showIcon
          message={testResult.r.ok
            ? `握手成功（${rows.find((x) => x.id === testResult.id)?.platform_id}）：H1 探活 ✓ · H2 身份对齐 ✓${testResult.r.pool_version ? ` · pool_version=${testResult.r.pool_version.slice(0, 12)}…` : ''}`
            : `握手失败${
              testResult.r.error_stage === 'ping' ? '（第 1 段：H1 探活）'
              : testResult.r.error_stage === 'handshake' ? '（第 2 段：H2 身份对齐）'
              : testResult.r.error_stage === 'config' ? '（配置不完整）' : ''}`}
          description={testResult.r.ok ? undefined : testResult.r.error}
          closable
          onClose={() => setTestResult(null)}
        />
      )}

      {/* 评审 round-2 #1：多行并发下发逐行回显结果（不再单槽互踩），行名从 rows 反查 */}
      {Object.entries(backfillResults).map(([idStr, r]) => {
        const row = rows.find((x) => x.id === Number(idStr))
        return (
          <Alert
            key={idStr}
            style={{ marginTop: 12 }}
            type={r.ok ? 'success' : 'error'}
            showIcon
            message={r.ok
              ? `回填已下发（${r.endpoint}）：项目 ${r.pack?.projects ?? 0} / 专题 ${r.pack?.topics ?? 0}` +
                `（源批 ${r.pack?.source_batch || '—'}，账本合并 ${r.pack?.batch_count ?? '?'} 批）` +
                ((r.pack?.skipped_rejected ?? 0) > 0
                  ? ` · 已剔除被平台否决日 ${r.pack?.skipped_rejected} 天不回灌` : '') +
                ` ——到本机操作台点「数据回填」物化；重拉邮件后已回填项目的逐日摘要零 LLM 重算`
              : `回填下发失败${row ? `（${row.platform_id}）` : ''}`}
            description={r.ok ? undefined : r.error}
            closable
            onClose={() => setBackfillResults((m) => { const n = { ...m }; delete n[Number(idStr)]; return n })}
          />
        )
      })}

      <Modal
        title={editing ? `编辑端点：${editing.platform_id}` : '新增对接标识'}
        open={modalOpen}
        onOk={handleSave}
        onCancel={() => setModalOpen(false)}
        confirmLoading={saving}
        okText={editing ? '保存' : '生成密钥并创建'}
        destroyOnHidden
      >
        <Form form={form} layout="vertical">
          <Form.Item
            name="platform_id"
            label="platform_id（标识）"
            extra="自定义、全表唯一；本机登记表填同一值。不能含空格与 URL 分隔符"
            rules={[{ required: true, message: '请填写标识' }]}
          >
            <Input placeholder="如 pm-platform-01" maxLength={64} disabled={!!editing} />
          </Form.Item>
          <Form.Item name="system_host" label="本机地址" rules={[{ required: true, message: '请填写本机地址' }]}>
            <Input placeholder="如 127.0.0.1（同机部署）或 192.168.1.100" maxLength={255} />
          </Form.Item>
          <Form.Item name="system_port" label="本机端口" rules={[{ required: true, message: '请填写端口' }]}>
            <InputNumber min={1} max={65535} style={{ width: '100%' }} />
          </Form.Item>
          <Form.Item name="remark" label="备注" extra="如「张三-国内邮箱」，便于多实例辨识">
            <Input maxLength={255} />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title={keyOnce?.rotated ? '密钥已轮换（旧密钥立即失效）' : '密钥已生成'}
        open={!!keyOnce}
        onOk={() => setKeyOnce(null)}
        onCancel={() => setKeyOnce(null)}
        okText="我已复制保存"
        cancelButtonProps={{ style: { display: 'none' } }}
      >
        <Alert
          type="warning"
          showIcon
          message="仅显示这一次，关闭后不再显示"
          description="请立即复制到本机操作台「平台对接登记」卡片的 system_key 并保存登记（两侧一致才能握手成功）。"
          style={{ marginBottom: 12 }}
        />
        <Typography.Paragraph>
          platform_id：<Typography.Text code>{keyOnce?.platform_id}</Typography.Text>
        </Typography.Paragraph>
        <Typography.Paragraph copyable={{ text: keyOnce?.system_key }}>
          密钥：<Typography.Text code>{keyOnce?.system_key}</Typography.Text>
        </Typography.Paragraph>
      </Modal>
    </Card>
  )
}
