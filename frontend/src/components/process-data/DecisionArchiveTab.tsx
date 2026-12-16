import { useCallback, useEffect, useState } from 'react'
import { Alert, Button, Collapse, Empty, Space, Tag, Typography } from 'antd'
import { ReloadOutlined } from '@ant-design/icons'
import { listArchive, type ArchiveProjectCard, type ArchiveTopicCard } from '../../api/processData'

/**
 * 决策库（设计 §四 · P5 点亮）：已确认数据的集中展示库——只含已确认日、只读。
 * 卡头角标：确认人 + 最近确认时间；时间线行保留各自确认时间。
 */
export default function DecisionArchiveTab({ onOpenSyncConfig }: { onOpenSyncConfig: () => void }) {
  const [projects, setProjects] = useState<ArchiveProjectCard[]>([])
  const [topics, setTopics] = useState<ArchiveTopicCard[]>([])
  const [spin, setSpin] = useState(false)
  const [err, setErr] = useState<string | null>(null)

  const load = useCallback(async () => {
    setSpin(true)
    try {
      const resp = await listArchive()
      setProjects(resp.projects)
      setTopics(resp.topics)
      setErr(null)
    } catch (e) {
      // 读不到 ≠ 没有已确认数据——单独呈现错误，不与空态文案混用
      setErr((e as Error).message)
    } finally {
      setSpin(false)
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  if (err && projects.length === 0 && topics.length === 0) {
    return (
      <Alert
        type="error"
        showIcon
        message="决策库加载失败"
        description={err}
        action={<Button size="small" onClick={load} loading={spin}>重试</Button>}
      />
    )
  }

  if (projects.length === 0 && topics.length === 0) {
    return (
      <Empty
        description="暂无已确认数据——在汇聚审核页确认后自动转入"
        style={{ padding: '80px 0' }}
      >
        <Button type="link" onClick={onOpenSyncConfig}>未配置对接？前往「对接配置」</Button>
      </Empty>
    )
  }

  return (
    <div>
      <Space style={{ marginBottom: 12 }}>
        <Button icon={<ReloadOutlined />} onClick={load} loading={spin}>刷新决策库</Button>
        <Typography.Text type="secondary">只读 · 已确认日按交付顺序展示（卡头为最近确认时间）</Typography.Text>
      </Space>
      {err && (
        <Alert type="warning" showIcon style={{ marginBottom: 12 }}
          message="刷新失败——下方为上次成功读取的数据" description={err} />
      )}

      {projects.length > 0 && (
        <>
          <Typography.Title level={5}>已确认项目（{projects.length}）</Typography.Title>
          <Collapse
            items={projects.map((p) => ({
              key: `p-${p.project_no}`,
              label: (
                <Space wrap>
                  <strong>{p.project_no}</strong>
                  <span>{p.project_name}</span>
                  {p.platform_status && <Tag color="blue">{p.platform_status}</Tag>}
                  <span>当前阶段：{p.current_stage || '—'}</span>
                  <span>{p.email_count} 封</span>
                  <Tag color="success">
                    确认人：{p.confirmed_by || '—'}
                    {p.confirmed_at ? ` · ${p.confirmed_at.replace('T', ' ').slice(0, 16)}` : ''}
                  </Tag>
                </Space>
              ),
              children: (
                <div>
                  <div style={{ marginBottom: 8 }}>最新动态：{p.latest_dynamic || '—'}</div>
                  {p.timelines.map((t) => (
                    <div
                      key={t.timeline_day}
                      style={{ borderTop: '1px solid var(--glass-border, #eee)', padding: '6px 0' }}
                    >
                      <Space wrap>
                        <Tag>{t.timeline_day}</Tag>
                        <span>{t.timeline_summary || '—'}</span>
                        <Tag color="success">
                          已确认{t.decided_by ? ` · ${t.decided_by}` : ''}
                          {t.decided_at ? ` ${t.decided_at.replace('T', ' ').slice(0, 16)}` : ''}
                        </Tag>
                      </Space>
                      <div style={{ color: 'var(--text-secondary, #888)' }}>
                        {t.key_owner ? `关键人：${t.key_owner}` : ''}
                        {t.mail_subject ? ` ｜ 主题：${t.mail_subject}` : ''}
                      </div>
                    </div>
                  ))}
                </div>
              ),
            }))}
          />
        </>
      )}

      {topics.length > 0 && (
        <>
          <Typography.Title level={5} style={{ marginTop: 24 }}>已确认专题（{topics.length}）</Typography.Title>
          <Collapse
            items={topics.map((t) => ({
              key: `t-${t.topic_code}`,
              label: (
                <Space wrap>
                  <Tag color="blue">{t.topic_code}</Tag>
                  <strong>{t.topic_name}</strong>
                  <span>{t.email_count} 封</span>
                  {t.confirm_status === 'local_confirmed' ? (
                    <Tag color="geekblue">系统端已人工审核通过</Tag>
                  ) : (
                    <Tag color="success">
                      确认人：{t.confirmed_by || '—'}
                      {t.confirmed_at ? ` · ${t.confirmed_at.replace('T', ' ').slice(0, 16)}` : ''}
                    </Tag>
                  )}
                </Space>
              ),
              children: (
                <div>
                  <div style={{ marginBottom: 8 }}>最新动态：{t.latest_dynamic || '—'}</div>
                  {t.timelines.map((tl) => (
                    <div
                      key={tl.timeline_day}
                      style={{ borderTop: '1px solid var(--glass-border, #eee)', padding: '6px 0' }}
                    >
                      <Space wrap>
                        <Tag>{tl.timeline_day}</Tag>
                        <span>{tl.timeline_summary || '—'}</span>
                        {tl.decision === 'confirm' ? (
                          <Tag color="success">
                            已确认{tl.decided_by ? ` · ${tl.decided_by}` : ''}
                            {tl.decided_at ? ` ${tl.decided_at.replace('T', ' ').slice(0, 16)}` : ''}
                          </Tag>
                        ) : tl.decision === 'reject' ? (
                          <Tag color="error">
                            已否决{tl.decided_by ? ` · ${tl.decided_by}` : ''}
                            {tl.decided_at ? ` ${tl.decided_at.replace('T', ' ').slice(0, 16)}` : ''}
                          </Tag>
                        ) : t.confirm_status === 'local_confirmed' ? (
                          <Tag color="geekblue">系统端已人工审核通过</Tag>
                        ) : (
                          <Tag>—</Tag>
                        )}
                      </Space>
                      <div style={{ color: 'var(--text-secondary, #888)' }}>
                        {tl.key_owner ? `关键人：${tl.key_owner}` : ''}
                        {tl.mail_subject ? ` ｜ 主题：${tl.mail_subject}` : ''}
                      </div>
                    </div>
                  ))}
                </div>
              ),
            }))}
          />
        </>
      )}
    </div>
  )
}
