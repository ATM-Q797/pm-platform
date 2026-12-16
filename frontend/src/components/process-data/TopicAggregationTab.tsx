import { useCallback, useEffect, useState } from 'react'
import { Button, Collapse, Empty, Form, Input, Modal, Space, Switch, Tag, Typography, message } from 'antd'
import { PlusOutlined, ReloadOutlined } from '@ant-design/icons'
import {
  createTopicMaster,
  listTopicCards,
  listTopicMaster,
  submitDecision,
  type DeliveryTopicCard,
  type TopicMaster,
} from '../../api/processData'

/** 专题时间线行状态中文角标（非 auto 终态不可再裁——设计 §2.2 状态来源） */
const TERMINAL_LABEL: Record<string, string> = {
  final: '终态（不可再裁）',
  local_confirmed: '系统端已人工审核通过',
  platform_confirmed: '平台已确认',
  pending_local: '本机待审',
}

/**
 * 专题汇聚与审核（设计 §三）——P3 数据面 + P5 日级决策：
 * 专题行仅 confirm_status=auto 的日提供「确认」「否决」（终态日角标不可再裁）。
 */
export default function TopicAggregationTab({ onOpenSyncConfig }: { onOpenSyncConfig: () => void }) {
  const [form] = Form.useForm()
  const [master, setMaster] = useState<TopicMaster[]>([])
  const [listLoading, setListLoading] = useState(false)
  const [modalOpen, setModalOpen] = useState(false)
  const [saving, setSaving] = useState(false)
  const [cards, setCards] = useState<DeliveryTopicCard[]>([])
  const [deciding, setDeciding] = useState<string | null>(null)

  const load = useCallback(async () => {
    setListLoading(true)
    try {
      setMaster(await listTopicMaster())
    } catch (e) {
      message.error((e as Error).message)
    } finally {
      setListLoading(false)
    }
  }, [])

  const loadCards = useCallback(async () => {
    try {
      const resp = await listTopicCards()
      setCards(resp.topics)
    } catch {
      // 卡片读不到不阻塞页面——空态仍可见
    }
  }, [])

  useEffect(() => {
    load()
    loadCards()
  }, [load, loadCards])

  const handleDecision = async (topicCode: string, day: string, decision: 'confirm' | 'reject') => {
    if (deciding !== null) return
    setDeciding(`${topicCode}|${day}|${decision}`)
    try {
      await submitDecision({ target_type: 'topic', target_code: topicCode, timeline_day: day, decision })
      message.success(decision === 'confirm' ? '已确认 —— 该日转入决策库' : '已否决 —— 该日已清除')
      loadCards()
    } catch (e) {
      message.error((e as Error).message)
    } finally {
      setDeciding(null)
    }
  }

  const openModal = () => {
    form.resetFields()
    form.setFieldsValue({ enabled: true })
    setModalOpen(true)
  }

  const handleSave = async () => {
    let values
    try {
      values = await form.validateFields()
    } catch {
      return // 校验失败：antd 已就地显示字段错误
    }
    setSaving(true)
    try {
      await createTopicMaster({
        topic_code: values.topic_code,
        display_name: values.display_name,
        criteria_desc: values.criteria_desc,
        keywords: values.keywords ?? '',
        exclude_words: values.exclude_words ?? '',
        senders: values.senders ?? '',
        enabled: values.enabled ?? true,
      })
      message.success('专题已录入——随下次数据同步下发本机')
      setModalOpen(false)
      load()
    } catch (e) {
      message.error((e as Error).message) // 409 重复码等后端可读原因
    } finally {
      setSaving(false)
    }
  }

  return (
    <div>
      <Space wrap style={{ marginBottom: 16 }}>
        <Button type="primary" icon={<PlusOutlined />} onClick={openModal}>
          专题录入
        </Button>
        <Button icon={<ReloadOutlined />} onClick={load} loading={listLoading}>
          刷新主数据
        </Button>
      </Space>

      {/* 待审专题卡数据面（P4 点亮） */}
      {cards.length === 0 ? (
        <Empty
          description="暂无待审数据——点击「数据同步」从邮件提取系统拉取"
          style={{ padding: '40px 0' }}
        >
          <Button type="link" onClick={onOpenSyncConfig}>未配置对接？前往「对接配置」</Button>
        </Empty>
      ) : (
        <Collapse
          items={cards.map((t) => ({
            key: t.topic_code,
            label: (
              <Space wrap>
                <Tag color="blue">{t.topic_code}</Tag>
                <strong>{t.topic_name}</strong>
                <span>{t.email_count} 封</span>
                <Tag>{t.confirm_status}</Tag>
              </Space>
            ),
            children: (
              <div>
                <div style={{ marginBottom: 8 }}>最新动态：{t.latest_dynamic || '—'}</div>
                {t.timelines.length === 0 ? (
                  <Typography.Text type="secondary">暂无时间线</Typography.Text>
                ) : (
                  t.timelines.map((tl) => (
                    <div
                      key={tl.timeline_day}
                      style={{
                        borderTop: '1px solid var(--glass-border, #eee)', padding: '6px 0',
                        display: 'flex', justifyContent: 'space-between', gap: 12, alignItems: 'flex-start',
                      }}
                    >
                      <div>
                        <Space wrap>
                          <Tag>{tl.timeline_day}</Tag>
                          <span>{tl.timeline_summary || '—'}</span>
                        </Space>
                        <div style={{ color: 'var(--text-secondary, #888)' }}>
                          {tl.key_owner ? `关键人：${tl.key_owner}` : ''}
                          {tl.mail_subject ? ` ｜ 主题：${tl.mail_subject}` : ''}
                        </div>
                      </div>
                      <div style={{ whiteSpace: 'nowrap' }}>
                        {tl.decision === 'confirm' ? (
                          <Tag color="success">
                            已确认 ✓ → 决策库{tl.decided_by ? ` · ${tl.decided_by}` : ''}
                            {tl.decided_at ? ` ${tl.decided_at.replace('T', ' ').slice(0, 16)}` : ''}
                          </Tag>
                        ) : tl.decision === 'reject' ? (
                          <Tag color="error">
                            已否决 ✕ 已清除{tl.decided_by ? ` · ${tl.decided_by}` : ''}
                            {tl.decided_at ? ` ${tl.decided_at.replace('T', ' ').slice(0, 16)}` : ''}
                          </Tag>
                        ) : tl.confirm_status === 'auto' ? (
                          <Space>
                            <Button size="small" type="primary"
                              loading={deciding === `${t.topic_code}|${tl.timeline_day}|confirm`}
                              disabled={deciding !== null}
                              onClick={(e) => { e.stopPropagation(); handleDecision(t.topic_code, tl.timeline_day, 'confirm') }}>
                              确认
                            </Button>
                            <Button size="small" danger
                              loading={deciding === `${t.topic_code}|${tl.timeline_day}|reject`}
                              disabled={deciding !== null}
                              onClick={(e) => { e.stopPropagation(); handleDecision(t.topic_code, tl.timeline_day, 'reject') }}>
                              否决
                            </Button>
                          </Space>
                        ) : (
                          <Tag>{TERMINAL_LABEL[tl.confirm_status ?? ''] ?? (tl.confirm_status || '终态')}</Tag>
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

      <Collapse
        style={{ marginTop: 24 }}
        items={[{
          key: 'master',
          label: `平台已录入专题（${master.length}）`,
          children: master.length === 0 ? (
            <Empty description="尚未录入专题——点「专题录入」建第一条" image={Empty.PRESENTED_IMAGE_SIMPLE} />
          ) : (
            <div>
              {master.map((t) => (
                <div key={t.id} style={{ padding: '8px 0', borderBottom: '1px solid var(--glass-border, #eee)' }}>
                  <Space wrap>
                    <Tag color="blue">{t.topic_code}</Tag>
                    <strong>{t.display_name}</strong>
                    <Tag color={t.enabled ? 'green' : 'default'}>{t.enabled ? '启用' : '停用'}</Tag>
                  </Space>
                  <div style={{ color: 'var(--text-secondary, #888)', marginTop: 4 }}>
                    判据：{t.criteria_desc || '—'}
                    {t.keywords ? ` ｜ 主题词：${t.keywords}` : ''}
                    {t.exclude_words ? ` ｜ 排除词：${t.exclude_words}` : ''}
                    {t.senders ? ` ｜ 发件人：${t.senders}` : ''}
                  </div>
                </div>
              ))}
            </div>
          ),
        }]}
      />

      <Modal
        title="专题录入"
        open={modalOpen}
        onOk={handleSave}
        onCancel={() => setModalOpen(false)}
        confirmLoading={saving}
        okText="录入"
        destroyOnHidden
      >
        <Form form={form} layout="vertical">
          <Form.Item
            name="topic_code"
            label="专题码 topic_code"
            extra="唯一标识；重复会被拒绝（一个码一个语义）。不能含空格与「｜」"
            rules={[{ required: true, message: '请填写专题码' }]}
          >
            <Input placeholder="如 cert、manual、grghk_std" maxLength={64} />
          </Form.Item>
          <Form.Item
            name="display_name"
            label="显示名"
            rules={[{ required: true, message: '请填写显示名' }]}
          >
            <Input placeholder="如 认证与合规" maxLength={255} />
          </Form.Item>
          <Form.Item
            name="criteria_desc"
            label="判据描述"
            extra="LLM 判定的锚文本——写清「什么样的邮件属于本专题」，越具体判定越准"
            rules={[{ required: true, message: '判据描述是 LLM 判定锚文本，必填' }]}
          >
            <Input.TextArea rows={3} maxLength={2000} placeholder="如：认证测试进度汇报类邮件，涉及 CE/FCC/RoHS 等认证的送样、进度、整改" />
          </Form.Item>
          <Form.Item name="keywords" label="主题词" extra="多个用「｜」分隔；命中辅助判定，可留空">
            <Input placeholder="认证｜CE｜送样" maxLength={2000} />
          </Form.Item>
          <Form.Item name="exclude_words" label="排除词" extra="多个用「｜」分隔；命中的排除出本专题，可留空">
            <Input placeholder="废料｜报废" maxLength={2000} />
          </Form.Item>
          <Form.Item name="senders" label="发件人" extra="多个用「｜」分隔；姓名或邮箱，可留空">
            <Input placeholder="张三｜zhangsan@grgbanking.com" maxLength={2000} />
          </Form.Item>
          <Form.Item name="enabled" label="是否启用" valuePropName="checked" extra="停用的专题不进本机判定锚定池">
            <Switch />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  )
}
