import { useCallback, useEffect, useState } from 'react'
import { Alert, Button, Card, Form, Input, InputNumber, Space, Typography, message } from 'antd'
import {
  ApiOutlined,
  CheckCircleOutlined,
  CloseCircleOutlined,
  SaveOutlined,
} from '@ant-design/icons'
import {
  DEFAULT_SYNC_PORT,
  getSyncConfig,
  testConnection,
  updateSyncConfig,
  type TestConnectionResult,
} from '../api/syncConfig'

/**
 * 对接配置（平台对接 P1 配置登记批）：
 * 本地邮件提取系统（协议「本机」）的地址/端口 + platform_id + 预共享 system_key 登记面。
 * 权限：仅 admin（/process-data 路由守卫同款）；system_key 回显脱敏，留空不改。
 * 依据 docs/平台对接协议.md §一 登记 / §二 H1 探活。
 */
export default function SyncConfigTab() {
  const [form] = Form.useForm()
  const [loading, setLoading] = useState(false)
  const [saving, setSaving] = useState(false)
  const [testing, setTesting] = useState(false)
  const [hasKey, setHasKey] = useState(false)
  const [protocolVersion, setProtocolVersion] = useState('')
  const [testResult, setTestResult] = useState<TestConnectionResult | null>(null)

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
    let values
    try {
      values = await form.validateFields()
    } catch {
      return  // 校验失败：antd 已就地显示字段错误（评审终轮#4，避免 unhandled rejection）
    }
    setSaving(true)
    try {
      const cfg = await updateSyncConfig({
        system_host: values.system_host,
        system_port: values.system_port,
        platform_id: values.platform_id,
        system_key: values.system_key ?? '',
      })
      setHasKey(cfg.has_system_key)
      form.setFieldValue('system_key', '')
      message.success('配置已保存')
    } catch (e) {
      message.error((e as Error).message)
    } finally {
      setSaving(false)
    }
  }

  const handleTest = async () => {
    setTesting(true)
    setTestResult(null)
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

  return (
    <Card title="数据同步配置" loading={loading} style={{ maxWidth: 640 }}>
      <Typography.Paragraph type="secondary" style={{ marginBottom: 16 }}>
        登记本地邮件提取系统（协议「本机」）的地址与平台身份；连接测试走协议 H1 探活（GET /ping）。
        协议版本 {protocolVersion || '—'}（软件常量，随版本升级）。
      </Typography.Paragraph>
      <Form form={form} layout="vertical" initialValues={{ system_port: DEFAULT_SYNC_PORT }}>
        <Form.Item
          name="system_host"
          label="本机地址"
          rules={[{ required: true, message: '请填写本机地址' }]}
        >
          <Input placeholder="如 192.168.1.100" />
        </Form.Item>
        <Form.Item
          name="system_port"
          label="本机端口"
          rules={[{ required: true, message: '请填写端口' }]}
        >
          <InputNumber min={1} max={65535} style={{ width: '100%' }} />
        </Form.Item>
        <Form.Item
          name="platform_id"
          label="平台标识 platform_id"
          rules={[{ required: true, message: '请填写 platform_id' }]}
        >
          <Input placeholder="握手时随 H2 发送" />
        </Form.Item>
        <Form.Item
          name="system_key"
          label="预共享 system_key"
          extra={hasKey ? '已设置；留空保持不变，填新值则覆盖' : '尚未设置'}
        >
          <Input.Password placeholder={hasKey ? '留空保持不变' : '填写预共享密钥'} />
        </Form.Item>
        <Form.Item>
          <Space>
            <Button type="primary" icon={<SaveOutlined />} onClick={handleSave} loading={saving}>
              保存配置
            </Button>
            <Button icon={<ApiOutlined />} onClick={handleTest} loading={testing}>
              连接测试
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
          />
        ) : (
          <Alert
            type="error"
            showIcon
            icon={<CloseCircleOutlined />}
            message="连接失败"
            description={testResult.error ?? '未知原因'}
          />
        )
      )}
    </Card>
  )
}
