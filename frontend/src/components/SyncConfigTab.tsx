import { useCallback, useEffect, useState } from 'react'
import { Alert, Button, Card, Form, Input, InputNumber, Space, Typography, message } from 'antd'
import {
  ApiOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  LinkOutlined,
  SaveOutlined,
} from '@ant-design/icons'
import {
  DEFAULT_SYNC_PORT,
  getSyncConfig,
  testConnection,
  testHandshake,
  updateSyncConfig,
  type HandshakeResult,
  type TestConnectionResult,
} from '../api/syncConfig'

/**
 * 对接配置（平台对接 P1 配置登记批 + 握手测试扩展）：
 * 本地邮件提取系统（协议「本机」）的地址/端口 + platform_id + 预共享 system_key 登记面。
 * 权限：仅 admin（/process-data 路由守卫同款）；system_key 回显脱敏，留空不改。
 * 依据 docs/平台对接协议.md §一 登记 / §二 H1 探活 + H2 身份对齐。
 */
export default function SyncConfigTab() {
  const [form] = Form.useForm()
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)
  const [handshakeTesting, setHandshakeTesting] = useState(false)
  const [hasKey, setHasKey] = useState(false)
  const [protocolVersion, setProtocolVersion] = useState('')
  const [testResult, setTestResult] = useState<TestConnectionResult | null>(null)
  const [handshakeResult, setHandshakeResult] = useState<HandshakeResult | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const cfg = await getSyncConfig()
      form.setFieldsValue({
        system_host: cfg.system_host,
        system_port: cfg.system_port,
        platform_id: cfg.platform_id,
        system_key: '',
      })
      setHasKey(cfg.has_system_key)
      setProtocolVersion(cfg.protocol_version)
    } catch (e) {
      message.error((e as Error).message)
    } finally {
      setLoading(false)
    }
  }, [form])

  useEffect(() => {
    load()
  }, [load])

  const handleSave = async () => {
    setSaving(true)
    try {
      if (await saveCurrent()) message.success('配置已保存')
    } finally {
      setSaving(false)
    }
  }

  // 先保存表单当前值再测试（用户 2026-12-14 根因修复：两个测试读的都是已保存库值，
  // 表单填了不点「保存配置」就不生效——“填了没覆盖 admin”即此故；现在测试前自动保存）
  const saveCurrent = async (): Promise<boolean> => {
    let values
    try {
      values = await form.validateFields()
    } catch {
      return false // 校验失败：antd 已就地显示字段错误
    }
    try {
      const cfg = await updateSyncConfig({
        system_host: values.system_host,
        system_port: values.system_port,
        platform_id: values.platform_id,
        system_key: values.system_key ?? '',
      })
      setHasKey(cfg.has_system_key)
      form.setFieldValue('system_key', '')
      return true
    } catch (e) {
      message.error((e as Error).message)
      return false
    }
  }

  const handleTest = async () => {
    setTesting(true)
    setTestResult(null)
    if (!(await saveCurrent())) { setTesting(false); return }
    try {
      const result = await testConnection()
      setTestResult(result)
    } catch (e) {
      // 请求级失败（如未配置地址 400）——同样展示可读原因
      setTestResult({ ok: false, protocol_version: null, latency_ms: null, error: (e as Error).message })
    } finally {
      setTesting(false)
    }
  }

  const handleHandshake = async () => {
    setHandshakeTesting(true)
    setHandshakeResult(null)
    if (!(await saveCurrent())) { setHandshakeTesting(false); return }
    try {
      const result = await testHandshake()
      setHandshakeResult(result)
      if (result.ok) message.success('握手成功——两侧身份对齐')
    } catch (e) {
      // 请求级失败（如未配置地址/凭据 400）——同样展示可读原因
      setHandshakeResult({
        ok: false, ping_ok: false, handshake_ok: null,
        pool_version: null, watermarks: null, warning: null,
        error: (e as Error).message, error_stage: 'config',
      })
    } finally {
      setHandshakeTesting(false)
    }
  }

  return (
    <Card title="数据同步配置" loading={loading} style={{ maxWidth: 680 }}>
      <Typography.Paragraph type="secondary" style={{ marginBottom: 16 }}>
        登记本地邮件提取系统（协议「本机」）的地址与平台身份；连接测试走协议 H1 探活（GET /ping），
        握手测试走 H1→H2 两段链（探活 → 身份对齐）。协议版本 {protocolVersion || '—'}（软件常量，随版本升级）。
      </Typography.Paragraph>
      <Form form={form} layout="vertical" initialValues={{ system_port: DEFAULT_SYNC_PORT }}>
        <Form.Item
          name="system_host"
          label="本机地址"
          rules={[{ required: true, message: '请填写本机地址' }]}
        >
          <Input placeholder="如 192.168.1.100（本机同机部署填 127.0.0.1）" />
        </Form.Item>
        <Form.Item
          name="system_port"
          label="本机端口"
          extra="邮件提取系统操作台端口（本机部署默认 8765）"
          rules={[{ required: true, message: '请填写端口' }]}
        >
          <InputNumber min={1} max={65535} style={{ width: '100%' }} />
        </Form.Item>
        <Form.Item
          name="platform_id"
          label="平台标识 platform_id"
          extra="须与本机登记表一致（登记表：本机 data/anchor_pool/platform_registry.json）"
          rules={[{ required: true, message: '请填写 platform_id' }]}
        >
          <Input placeholder="如 pm-platform-01" />
        </Form.Item>
        <Form.Item
          name="system_key"
          label="预共享 system_key"
          extra={hasKey ? '已设置；留空保持不变，填新值则覆盖' : '尚未设置'}
        >
          <Input.Password placeholder={hasKey ? '留空保持不变' : '填写预共享密钥'} />
        </Form.Item>
        <Form.Item>
          <Space wrap>
            <Button type="primary" icon={<SaveOutlined />} onClick={handleSave} loading={saving}>
              保存配置
            </Button>
            <Button icon={<ApiOutlined />} onClick={handleTest} loading={testing}>
              连接测试（H1 探活）
            </Button>
            <Button type="primary" ghost icon={<LinkOutlined />} onClick={handleHandshake} loading={handshakeTesting}>
              握手测试（H1→H2）
            </Button>
          </Space>
        </Form.Item>
      </Form>

      {testResult && (
        testResult.ok ? (
          <Alert
            type="success"
            showIcon
            icon={<CheckCircleOutlined />}
            message={`连接成功（协议 ${testResult.protocol_version ?? '未知'}，${testResult.latency_ms ?? '-'} ms）`}
            style={{ marginBottom: 12 }}
          />
        ) : (
          <Alert
            type="error"
            showIcon
            icon={<CloseCircleOutlined />}
            message="连接失败（H1 探活）"
            description={testResult.error ?? '未知原因'}
            style={{ marginBottom: 12 }}
          />
        )
      )}

      {handshakeResult && (
        handshakeResult.ok ? (
          <Alert
            type="success"
            showIcon
            icon={<CheckCircleOutlined />}
            message="握手成功（H1 探活 ✓ · H2 身份对齐 ✓）"
            description={
              <div style={{ whiteSpace: 'pre-wrap' }}>
                {`锚定池版本 pool_version：${handshakeResult.pool_version ?? '—'}`}
                {`\n增量水位：${(handshakeResult.watermarks ?? []).length} 个文件夹${
                  (handshakeResult.watermarks ?? [])
                    .map((w) => `\n  · ${w.folder}（last_uid=${w.last_uid}，上次同步 ${w.last_sync_at}）`)
                    .join('')
                }`}
                {handshakeResult.warning ? `\n⚠ ${handshakeResult.warning}` : ''}
              </div>
            }
          />
        ) : (
          <Alert
            type="error"
            showIcon
            icon={<CloseCircleOutlined />}
            message={
              handshakeResult.error_stage === 'ping'
                ? '握手失败在第 1 段：H1 探活（服务未启动或地址/端口不通）'
                : handshakeResult.error_stage === 'handshake'
                ? '握手失败在第 2 段：H2 身份对齐（platform_id / system_key 与本机登记表不一致）'
                : '握手失败：配置不完整'
            }
            description={handshakeResult.error ?? '未知原因'}
          />
        )
      )}
    </Card>
  )
}
