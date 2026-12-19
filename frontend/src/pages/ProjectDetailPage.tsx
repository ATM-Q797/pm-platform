import { useEffect, useState, useCallback } from 'react'
import prefersReducedMotion from '../hooks/prefersReducedMotion'
import { useParams, useNavigate } from 'react-router-dom'
import { Card, Descriptions, Tag, Button, Space, Segmented, Spin, message, Switch, Result, Modal, Timeline, Empty } from 'antd'
import { ArrowLeftOutlined, PlusOutlined, StarFilled, StarOutlined, EditOutlined, HistoryOutlined, LineChartOutlined } from '@ant-design/icons'
import { getProject, setFavorite, getCriticalPath, getProjectHealth, getProjectDynamics } from '../api/projects'
import { getMe } from '../api/auth'
import { listDataChangeEvents } from '../api/audit'
import type { DataChangeEvent } from '../api/audit'
import type { ProjectDetail, HealthStatus } from '../types'
import { HealthFactList } from '../components/ProjectList/HealthStatusCell'
import GanttChart from '../components/Gantt/GanttChart'
import PhaseEditor from '../components/PhaseEditor/PhaseEditor'
import ProjectEditModal from '../components/ProjectEditModal'
import TrendSection from '../components/ProjectDetail/TrendSection'

const STATUS_COLOR: Record<string, string> = {
  进行中: 'processing',
  已完成: 'success',
  未开始: 'default',
  搁置: 'warning',
}

// 过程事件来源中文标签（P1 时间线）
const SOURCE_LABEL: Record<string, string> = {
  direct_edit: '详情页直改',
  report_edit: '填报页修改',
  approval: '审批通过',
  rework: '返工',
}
const SOURCE_COLOR: Record<string, string> = {
  direct_edit: 'blue',
  report_edit: 'cyan',
  approval: 'green',
  rework: 'orange',
}

function ChangeTimeline({ events }: { events: DataChangeEvent[] }) {
  if (events.length === 0) {
    return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无变更记录（自上线日起记录）" />
  }
  return (
    <Timeline
      items={events.map((e) => ({
        color: SOURCE_COLOR[e.source] || 'gray',
        children: (
          <div style={{ fontSize: 12.5, lineHeight: 1.7 }}>
            <span style={{ fontWeight: 600 }}>{e.field_label || e.field}</span>
            {'  '}
            <span style={{ color: 'var(--text-secondary)' }}>
              {e.old_value === null ? '（空）' : e.old_value} → {e.new_value === null ? '（空）' : e.new_value}
            </span>
            <div style={{ color: 'var(--text-tertiary)' }}>
              {e.changed_by_name || '（已注销）'} · {e.created_at ? new Date(e.created_at).toLocaleString('zh-CN') : ''}
              {e.phase_name ? ` · ${e.phase_name}` : ''} ·{' '}
              <Tag color={SOURCE_COLOR[e.source] || 'default'} style={{ marginInlineEnd: 0 }}>
                {SOURCE_LABEL[e.source] || e.source}
              </Tag>
              {e.reason ? ` · 理由：${e.reason}` : ''}
            </div>
          </div>
        ),
      }))}
    />
  )
}

export default function ProjectDetailPage() {
  const { id } = useParams<{ id: string }>()
  const navigate = useNavigate()
  const projectId = Number(id)
  const [project, setProject] = useState<ProjectDetail | null>(null)
  const [loading, setLoading] = useState(true)
  const [editingPhase, setEditingPhase] = useState<number | null | undefined>(undefined)
  // 用于强制刷新甘特图组件（数据变更后重新加载）
  const [ganttKey, setGanttKey] = useState(0)
  const [favorited, setFavorited] = useState(false)
  // 甘特图时间轴尺度
  const [ganttScale, setGanttScale] = useState<'day' | 'week' | 'month'>('week')
  const [showCritical, setShowCritical] = useState(false) // 关键路径高亮开关
  // 关键路径工期（详情页展示，T3）
  const [criticalDuration, setCriticalDuration] = useState<number | null>(null)
  const [criticalPathNames, setCriticalPathNames] = useState<string[]>([])
  const [userRole, setUserRole] = useState<string>('viewer')
  // 顶部"编辑"弹窗(与项目列表共享同一 ProjectEditModal,免回列表改主状态)
  const [editOpen, setEditOpen] = useState(false)
  // 健康度（8-2）：列表随行字段不进详情接口（ProjectDetail 不含 health），单独拉取；搁置 409 → null 显示「—」
  const [health, setHealth] = useState<HealthStatus | null>(null)
  // 最新动态（决策库已确认面，US1）：独立拉取不阻塞主加载；空串 = 无已确认数据不渲染（R3 零痕迹）
  const [latestDynamic, setLatestDynamic] = useState<string>('')
  // 变更时间线（P1）：弹窗显示，固定 7 天滚动窗口，数据永久留存后台
  const [events, setEvents] = useState<DataChangeEvent[]>([])
  const [timelineOpen, setTimelineOpen] = useState(false)
  const [eventLimit, setEventLimit] = useState(50)
  // 进度趋势（8-3，用户 2026-11-11 裁定改弹窗式）：入口在页头与「变更情况」并排
  const [trendOpen, setTrendOpen] = useState(false)

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const [data, favorites, cp] = await Promise.all([
        getProject(projectId),
        // 收藏列表失败不阻塞主加载（与关键路径同容错模式，评审 #16 🟡：误报「项目不存在」的根因）
        fetch('/api/projects/favorites').then((r) => (r.ok ? r.json() : [])).catch(() => [] as number[]),
        getCriticalPath(projectId).catch(() => null), // 关键路径计算失败不阻塞页面
      ])
      setProject(data)
      setFavorited(Array.isArray(favorites) && (favorites as number[]).includes(data.id))
      setCriticalDuration(cp && cp.total_duration > 0 ? cp.total_duration : null)
      setCriticalPathNames(cp?.path || [])
    } catch (e) {
      message.error((e as Error).message)
    } finally {
      setLoading(false)
    }
    // 健康度失败不阻塞页面（据置 409 / 专项 403 → 隐藏区块）；放 try 外——评审 #80：
    // 原在 try 内，若 fetch 异常会误报主加载错误；失败仅隐藏区块（catch 置 null）
    getProjectHealth(projectId).then(setHealth).catch(() => setHealth(null))
    // 最新动态同模式（AC3）：接口失败/专项 403 → 置空不渲染，不阻塞主内容；无已确认数据后端回空形状同样不渲染
    getProjectDynamics(projectId).then((d) => setLatestDynamic(d.latest_dynamic || '')).catch(() => setLatestDynamic(''))
    // 变更时间线同样不阻塞主加载（接口失败仅隐藏区块）
    listDataChangeEvents({ project_id: projectId, days: 7, limit: eventLimit }).then(setEvents).catch(() => setEvents([]))
  }, [projectId, eventLimit])

  useEffect(() => {
    load()
  }, [load])

  // 加载当前用户角色
  useEffect(() => {
    getMe().then((u) => setUserRole(u.role)).catch(() => {})
  }, [])

  const handlePhaseClick = (phaseId: number) => {
    setEditingPhase(phaseId)
  }

  const handleAddPhase = () => {
    setEditingPhase(null) // null = 创建模式
  }

  const handlePhaseSaved = () => {
    setGanttKey((k) => k + 1)
    load()
  }

  if (loading && !project) {
    return <Spin size="large" style={{ display: 'block', margin: '100px auto' }} />
  }

  if (!project) {
    return <Card>项目不存在</Card>
  }

  // 专项项目隔离（SPECIAL_PROJECT §4.2）：非 admin/manager 访问专项详情 → 403 提示
  // （后端已 403，此处提供友好提示）
  if (project.is_special && userRole !== 'admin' && userRole !== 'manager') {
    return (
      <Card>
        <Result
          status="403"
          title="无权访问"
          subTitle="专项项目仅管理员或项目负责人可访问"
          extra={
            <Button type="primary" onClick={() => navigate('/projects')}>
              返回项目列表
            </Button>
          }
        />
      </Card>
    )
  }

  return (
    <div>
      <Space style={{ marginBottom: 16 }}>
        <Button icon={<ArrowLeftOutlined />} onClick={() => navigate(project.is_special ? '/special-projects' : '/projects')}>
          返回{project.is_special ? '专项列表' : '列表'}
        </Button>
      </Space>

      <Card style={{ marginBottom: 16 }}>
        <Descriptions
          size="small"
          column={{ xs: 1, sm: 2, md: 3, lg: 4 }}
          labelStyle={{ width: 110, flexShrink: 0, whiteSpace: 'nowrap' }}
          title={
            <Space wrap>
              <span style={{ fontSize: 16, fontWeight: 600 }}>
                #{project.code} {project.name}
              </span>
              <Tag color={STATUS_COLOR[project.status] || 'default'}>{project.status}</Tag>
              <a
                onClick={() => {
                  const target = !favorited
                  setFavorited(target)
                  setFavorite(project.id, target).catch((e) => {
                    setFavorited(!target)
                    message.error('操作失败：' + (e as Error).message)
                  })
                }}
                style={{ fontSize: 18, color: favorited ? 'var(--neu-warning)' : 'var(--text-tertiary)' }} /* 星标色对齐 columns.tsx 先例（原 #fadb14/#d9d9d9） */
                title={favorited ? '取消关注' : '关注（置顶）'}
              >
                {favorited ? <StarFilled /> : <StarOutlined />}
              </a>
              {/* 编辑对观察者/填报人不显示（用户 2026-11-11 权限分级需求 4；2026-11-23 列表预览批 reporter 同 viewer）；变更情况/进度趋势是只读视图，保留 */}
              {userRole !== 'viewer' && userRole !== 'reporter' && (
                <Button size="small" type="link" icon={<EditOutlined />} onClick={() => setEditOpen(true)}>
                  编辑
                </Button>
              )}
              <Button size="small" type="link" icon={<HistoryOutlined />} onClick={() => setTimelineOpen(true)}>
                变更情况
              </Button>
              {/* 进度趋势入口（8-3，用户 2026-11-11 裁定：与变更情况并排，点击弹窗显示） */}
              <Button size="small" type="link" icon={<LineChartOutlined />} onClick={() => setTrendOpen(true)}>
                进度趋势
              </Button>
            </Space>
          }
        >
          <Descriptions.Item label="状态">
            <Tag color={STATUS_COLOR[project.status] || 'default'}>{project.status}</Tag>
          </Descriptions.Item>
          <Descriptions.Item label="市场">
            <Tag color="blue">{project.market}</Tag>
          </Descriptions.Item>
          <Descriptions.Item label="类目">{project.category}</Descriptions.Item>
          <Descriptions.Item label="负责人">{project.owner}</Descriptions.Item>
          <Descriptions.Item label="计划周期">
            {project.plan_start || '?'} ~ {project.plan_end || '?'}
          </Descriptions.Item>
          <Descriptions.Item label="关键路径工期">
            {criticalDuration !== null ? (
              <span style={{ color: 'var(--neu-danger)' /* 原 #ff4d4f */, fontWeight: 600, whiteSpace: 'nowrap' }}>{criticalDuration} 天</span>
            ) : (
              <span style={{ color: 'var(--text-tertiary)', whiteSpace: 'nowrap' }}>—</span>
            )}
          </Descriptions.Item>
          <Descriptions.Item label="阶段数">{project.phases?.length || 0}</Descriptions.Item>
          <Descriptions.Item label="依赖数">{project.dependencies?.length || 0}</Descriptions.Item>
          {project.priority && (
            <Descriptions.Item label="优先级">
              <Tag color={project.priority === '高' ? 'red' : project.priority === '中' ? 'orange' : 'default'}>
                {project.priority}
              </Tag>
            </Descriptions.Item>
          )}
          <Descriptions.Item label="关键路径" span={4}>
            {criticalPathNames.length > 0 ? (
              <span style={{ display: 'inline-flex', flexWrap: 'wrap', gap: 4, alignItems: 'center' }}>
                {criticalPathNames.map((n, i) => (
                  <span key={i} style={{ display: 'inline-flex', alignItems: 'center', gap: 4 }}>
                    <Tag color="red" style={{ margin: 0 }}>{n}</Tag>
                    {i < criticalPathNames.length - 1 && <span style={{ color: 'var(--text-tertiary)' }}>→</span>}
                  </span>
                ))}
              </span>
            ) : (
              <span style={{ color: 'var(--text-tertiary)' }}>（无有效日期阶段，无法计算）</span>
            )}
          </Descriptions.Item>
        </Descriptions>

        {/* 健康度区（8-2 规则灯）：横向铺开，档位徽章 + 事实清单 + 固定文案同一行 */}
        {health && (
          <div
            style={{
              marginTop: 12,
              padding: '8px 12px',
              borderRadius: 6,
              background: 'var(--glass-bg-subtle)' /* 淡档面材 token（原 rgba(255,255,255,.03) 写死） */,
            }}
          >
            <HealthFactList health={health} />
          </div>
        )}

        {/* 最新动态（决策库已确认面，US1/AC1）：健康度同层紧随其后，面材同 token；
            latest_dynamic 非空才渲染（AC2 无数据不出现；AC3 失败已 catch 置空） */}
        {latestDynamic && (
          <div
            style={{
              marginTop: 12,
              padding: '8px 12px',
              borderRadius: 6,
              background: 'var(--glass-bg-subtle)',
              display: 'flex',
              gap: 10,
              alignItems: 'baseline',
            }}
          >
            <span style={{ fontWeight: 600, whiteSpace: 'nowrap', fontSize: 12.5 }}>最新动态</span>
            <span style={{ fontSize: 12.5, color: 'var(--text-secondary)' }}>{latestDynamic}</span>
          </div>
        )}
      </Card>

      {/* 进度趋势弹窗（8-3，用户 2026-11-11 两次裁定演进：与变更情况并排入口 + 弹窗直接显示，不再折叠）：
          destroyOnHidden 保证每次打开重新挂载 TrendSection（挂载即拉最新数据；关闭即卸载回收 ECharts 实例）。
          专项 403 / 加载失败 → TrendSection 自隐藏（弹窗空内容；瞬时故障无提示属已知取舍，与健康度区块同模式） */}
      <Modal
        title="进度趋势"
         open={trendOpen}
         transitionName={prefersReducedMotion() ? '' : 'pm-modal'}
         onCancel={() => setTrendOpen(false)}
        footer={null}
        width={820}
        destroyOnHidden
      >
        <TrendSection projectId={projectId} />
      </Modal>

      {/* 变更情况弹窗（P1）：字段级审计历史，数据同时作为分析板块数据源 */}
      <Modal
        title="变更情况（最近 7 天）"
         open={timelineOpen}
         transitionName={prefersReducedMotion() ? '' : 'pm-modal'}
         onCancel={() => setTimelineOpen(false)}
        footer={null}
        width={640}
      >
        <ChangeTimeline events={events} />
        {events.length >= eventLimit && (
          <div style={{ textAlign: 'center', marginTop: 12 }}>
            <Button size="small" onClick={() => setEventLimit(l => l + 50)}>加载更多</Button>
          </div>
        )}
        {events.length > 0 && events.length < eventLimit && (
          <div style={{ textAlign: 'center', color: 'var(--text-tertiary)', fontSize: 12, marginTop: 8 }}>
            共 {events.length} 条 · 仅显示最近 7 天
          </div>
        )}
      </Modal>

      <Card
        className="pm-no-blur"
        size="small"
        title={`甘特图 · ${project.phases?.length || 0} 个阶段`}
        extra={
          <Space>
            {(userRole === 'admin' || userRole === 'manager') && (
              <Button size="small" type="primary" icon={<PlusOutlined />} onClick={handleAddPhase}>
                添加阶段
              </Button>
            )}
            <Segmented
              options={[
                { label: '日', value: 'day' },
                { label: '周', value: 'week' },
                { label: '月', value: 'month' },
              ]}
              value={ganttScale}
              onChange={(val) => setGanttScale(val as 'day' | 'week' | 'month')}
            />
            <span style={{ fontSize: 13, color: 'var(--text-secondary)' }}>
              关键路径
              <Switch
                size="small"
                style={{ marginLeft: 6 }}
                checked={showCritical}
                onChange={setShowCritical}
              />
            </span>
          </Space>
        }
      >
        {loading ? (
          <Spin style={{ display: 'block', margin: '60px auto' }} />
        ) : (
          <GanttChart
            key={ganttKey}
            projectId={projectId}
            scale={ganttScale}
            showCritical={showCritical}
            readonly={userRole === 'viewer' || userRole === 'reporter'} // 观察者/填报人只读（用户 2026-11-11 需求 4；2026-11-23 列表预览批 reporter 同 viewer）：禁用任务拖动与依赖增删
            onPhaseClick={handlePhaseClick}
            onDepsChanged={() => {
              // 依赖连线增删成功 → 关键路径工期/路径名随依赖刷新（用户 2026-08-28）
              setGanttKey((k) => k + 1)
              load()
            }}
          />
        )}
        <div style={{ marginTop: 8, fontSize: 12, color: 'var(--text-tertiary)' }}>
          {userRole === 'viewer' || userRole === 'reporter'
            ? '提示：只读模式——点击甘特条查看详情（通过编辑面板查看日期）'
            : '提示：悬停任务条两端圆形手柄拖到另一条 = 创建依赖连线 ｜ 右键连线删除 ｜ 点击甘特条编辑阶段详情（通过编辑面板修改日期）'}
        </div>
      </Card>

      <PhaseEditor
        phaseId={editingPhase}
        projectId={projectId}
        defaultSequence={(project?.phases?.length ? Math.max(...project.phases.map(p => p.sequence)) + 1 : 1)}
        userRole={userRole}
        readonly={userRole === 'viewer' || userRole === 'reporter'} // 观察者/填报人只读（2026-11-11 需求 4；2026-11-23 列表预览批 reporter 同 viewer）
        specialProject={!!project.is_special}
        onClose={() => setEditingPhase(undefined)}
        onSaved={handlePhaseSaved}
      />

      {/* 项目编辑弹窗(与列表页共享;保存后刷新详情 + 甘特) */}
      {project && (
        <ProjectEditModal
          project={{ ...project, is_special: project.is_special } as ProjectDetail}
          open={editOpen}
          onClose={() => setEditOpen(false)}
          onSaved={() => { setGanttKey((k) => k + 1); load() }}
        />
      )}
    </div>
  )
}
