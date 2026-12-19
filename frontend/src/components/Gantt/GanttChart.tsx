import { useEffect, useRef, useState } from 'react'
import { Modal } from 'antd'
import { applyGanttConfig, setScale, setCriticalHighlight } from './ganttConfig'
import { setupPan, cleanupPan } from './panUtils'
import { drawTodayMarker } from './todayMarker'
import { drawDynamicDots, setDynamicDotClickHandler, clearDynamicDots } from './dynamicDots'
import { getProjectGantt, getProject, getCriticalPath } from '../../api/projects'
import type { GanttDynamicDay } from '../../types'
import { createDependency, deleteDependency } from '../../api/phases'
import { listResources } from '../../api/resources'
import 'dhtmlx-gantt/codebase/dhtmlxgantt.css'
import './gantt.css'

interface Props {
  projectId: number
  scale?: 'day' | 'week' | 'month'
  showCritical?: boolean // 关键路径高亮开关（默认关）
  readonly?: boolean // 只读模式（观察者）：禁用任务拖动与依赖连线增删（用户 2026-11-11 权限分级需求 4）
  onPhaseClick: (phaseId: number) => void
  onDepsChanged?: () => void // 依赖连线增删成功后通知父级（关键路径随依赖更新，用户 2026-08-28）
}

export default function GanttChart({ projectId, scale = 'week', showCritical = false, readonly = false, onPhaseClick, onDepsChanged }: Props) {
  const containerRef = useRef<HTMLDivElement>(null)
  // 保存 gantt 实例引用，供 scale 切换 useEffect 使用
  const ganttRef = useRef<any>(null)
  // 依赖变更回调（ref 同步，事件处理器内取最新）
  const onDepsChangedRef = useRef(onDepsChanged)
  onDepsChangedRef.current = onDepsChanged
  // 用 ref 同步最新的 scale 值，供初始化 useEffect（依赖 projectId）在
  // gantt.init 之后立即应用正确尺度，避免组件重建后尺度与 Segmented 控件不一致
  const scaleRef = useRef(scale)
  scaleRef.current = scale
  // 同步关键路径开关状态（初始化/切换时读取）
  const showCriticalRef = useRef(showCritical)
  showCriticalRef.current = showCritical
  // 同步只读开关（初始化 effect 仅依赖 projectId，经 ref 读最新值）
  const readonlyRef = useRef(readonly)
  readonlyRef.current = readonly
  // 缓存关键路径 phase id（避免重复请求）
  const criticalIdsRef = useRef<Set<number> | null>(null)
  // 动态信息行（决策库已确认日）：行 id 与日详情缓存（重绘时机复用，避免逐次遍历 gantt 数据）
  const dynRowIdRef = useRef<number>(0)
  const dynDaysRef = useRef<GanttDynamicDay[]>([])
  // 刻度块点击弹窗状态（该日 dynamic_days 载荷原样；展示面仅摘要 + 关键人，见下方 Modal）
  const [dynDay, setDynDay] = useState<GanttDynamicDay | null>(null)

  // 切换关键路径开关：开 → 请求并高亮；关 → 清除高亮
  useEffect(() => {
    const gantt = ganttRef.current
    if (!gantt || !containerRef.current) return
    if (showCritical) {
      getCriticalPath(projectId).then((r) => {
        if (!showCriticalRef.current) return // 已切换关闭，丢弃结果
        criticalIdsRef.current = new Set(r.critical_phase_ids)
        setCriticalHighlight(criticalIdsRef.current)
        gantt.render()
      }).catch(() => {
        gantt.message({ text: '关键路径计算失败', type: 'error', expire: 3000 })
      })
    } else {
      criticalIdsRef.current = null
      setCriticalHighlight(null)
      gantt.render()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [showCritical])

  useEffect(() => {
    let gantt: any = null
    let destroyed = false
    const handlers: string[] = []
    const init = async () => {
      try {
        const mod = await import('dhtmlx-gantt')
        gantt = mod.gantt
        ganttRef.current = gantt
        if (destroyed || !containerRef.current) return
        applyGanttConfig(gantt)
        // 只读模式（观察者）：dhtmlx 级禁用任务拖动与依赖连线增删——UI 不再暴露写入口
        // （后端 check_phase_access 对 viewer 本就 403，此处是 UI 层一致性，用户 2026-11-11 权限分级需求 4）
        gantt.config.readonly = readonlyRef.current
        // 拖拽创建依赖连线 → 保存到后端；成功后通知父级（关键路径随依赖更新——用户 2026-08-28）
        const linkAddH = gantt.attachEvent('onAfterLinkAdd', async (_id: any, link: any) => {
          try {
            await createDependency(projectId, {
              from_phase_id: link.source,
              to_phase_id: link.target,
              type: mapLinkType(link.type),
            })
            gantt.message({ text: '已创建依赖', expire: 1500 })
            onDepsChangedRef.current?.()
          } catch (e) {
            gantt.message({ text: '创建依赖失败', type: 'error', expire: 3000 })
          }
        })
        handlers.push(linkAddH)
        // 删除依赖连线（右键点击连线→删除）
        const linkDelH = gantt.attachEvent('onAfterLinkDelete', async (id: any) => {
          try {
            await deleteDependency(Number(id))
            gantt.message({ text: '已删除依赖', expire: 1500 })
            onDepsChangedRef.current?.()
          } catch (e) {
            gantt.message({ text: '删除依赖失败', type: 'error', expire: 3000 })
          }
        })
        handlers.push(linkDelH)
        const [ganttData, projectDetail, resources] = await Promise.all([
          getProjectGantt(projectId), getProject(projectId), listResources(),
        ])
        if (destroyed) return
        // 动态信息行（决策库已确认日，后端 build_gantt 注入）：缓存行 id 与日详情供重绘时机复用
        const dynTask = (ganttData.data as any[]).find((t) => Array.isArray(t.dynamic_days) && t.dynamic_days.length > 0)
        dynRowIdRef.current = dynTask ? Number(dynTask.id) : 0
        dynDaysRef.current = dynTask?.dynamic_days || []
        // 初始开关打开：请求关键路径并准备高亮（render 时生效）
        if (showCriticalRef.current) {
          try {
            const cp = await getCriticalPath(projectId)
            criticalIdsRef.current = new Set(cp.critical_phase_ids)
            setCriticalHighlight(criticalIdsRef.current)
          } catch { /* 计算失败不阻塞甘特图渲染 */ }
        }
        const phaseMap = new Map<number, any>()
        for (const ph of projectDetail.phases || []) phaseMap.set(ph.id, ph)
        const resourceMap = new Map<number, string>()
        for (const r of resources) resourceMap.set(r.id, r.name)
        const tasks = ganttData.data.map((t: any) => {
          const phase = phaseMap.get(t.id)
          const enriched: any = { ...t }
          if (phase) {
            enriched.status = phase.status
            enriched.assignee_names = phase.assignees?.map((a: any) => resourceMap.get(a.id) || a.name).join('、') || ''
            enriched.remark = phase.remark || '' // 甘特悬浮显示备注（SPECIAL_PROJECT §五）
          }
          return enriched
        })
        gantt.init(containerRef.current)
        gantt.clearAll()
        gantt.parse({ data: tasks, links: ganttData.links })
        gantt.render()
        // 初始化后立即应用当前 scale（组件重建时保持编辑前的尺度一致）
        setScale(gantt, scaleRef.current)
        // 今天标记线：dhtmlx-gantt 10.0 社区版无内置 marker 插件，
        // 用 posFromDate 算出今天在时间轴上的 X 坐标，自绘一条竖线。
        drawTodayMarker(gantt, containerRef.current)
        // 动态刻度块（决策库已确认日）：初始渲染后按动态行节点锚定自绘（设计 §3.2）
        drawDynamicDots(gantt, containerRef.current, dynRowIdRef.current, dynDaysRef.current)

        // 空白处拖动平移：在时间轴空白区按住左键拖动，实现左右平移。
        // 必须在 gantt.init() 之后注册（此时 .gantt_data_area DOM 已创建）。
        setupPan(gantt, containerRef.current)

        // 刻度块重绘时机（设计 §3.2 + 实施轮核实结论）：onGanttRender 渲染兑底 + onGanttScroll
        // 滚动驱动行节点重建（smart_rendering 下滚动重建行 DOM 不经 onGanttRender——
        // dhtmlxgantt.js keyboard_navigation 钩 _redrawTasks 先例实证），两者补齐滚动重绘。
        const redrawDots = () => {
          if (!destroyed && containerRef.current) {
            drawDynamicDots(gantt, containerRef.current, dynRowIdRef.current, dynDaysRef.current)
          }
        }
        const ganttRenderH = gantt.attachEvent('onGanttRender', () => setTimeout(redrawDots, 0))
        handlers.push(ganttRenderH)
        const ganttScrollH = gantt.attachEvent('onGanttScroll', () => setTimeout(redrawDots, 0))
        handlers.push(ganttScrollH)
        // 刻度块点击 → 弹该日摘要（模块级回调注入；组件卸载 clearDynamicDots 置 null）
        setDynamicDotClickHandler((day) => setDynDay(day))
      } catch (e) {
        console.error('GanttChart 初始化失败:', e)
      }
    }
    init()

    // 点击捕获：只对右侧甘特图任务条（.gantt_task_line）触发编辑，
    // 不响应左侧 grid 行（.gantt_row）的点击
    const handleContainerClick = (e: MouseEvent) => {
      const target = e.target as HTMLElement
      // 只匹配任务条（gantt_task_line），不匹配 grid 行（gantt_row）
      const taskBar = target.closest('.gantt_task_line') as HTMLElement | null
      if (taskBar) {
        const tid = Number(taskBar.getAttribute('task_id'))
        if (tid > 0) onPhaseClick(tid)  // 跳过项目行（id 为负）
      }
    }
    containerRef.current?.addEventListener('click', handleContainerClick)

    return () => {
      destroyed = true
      containerRef.current?.removeEventListener('click', handleContainerClick)
      cleanupPan()
      clearDynamicDots(containerRef.current)  // 刻度块清除 + 点击回调解绑（防悬挂引用）
      if (gantt) { for (const h of handlers) gantt.detachEvent(h); gantt.clearAll() }
    }
  }, [projectId])

  // 尺度切换：scale 变化时调用 setScale 重新渲染时间轴，并重绘今天标记线与动态刻度块
  useEffect(() => {
    if (ganttRef.current) {
      setScale(ganttRef.current, scale)
      // setScale 内部调了 render()，这里在渲染后重绘标记线与刻度块（新坐标，AC5 三尺度对准）
      if (containerRef.current) {
        setTimeout(() => {
          drawTodayMarker(ganttRef.current, containerRef.current!)
          drawDynamicDots(ganttRef.current, containerRef.current!, dynRowIdRef.current, dynDaysRef.current)
        }, 0)
      }
    }
  }, [scale])

  return (
    <div>
      <div ref={containerRef} className="pm-gantt-container" style={{ width: '100%', height: 'clamp(420px, calc(100vh - 380px), 900px)' }} />

      {/* 动态刻度块弹窗（AC6）：仅展示当日摘要 + 关键人两块（邮件主题与确认人不展示，用户 2026-12-18 二次裁定；类型 GanttDynamicDay 载荷零触碰）；空值显示「—」 */}
      <Modal
        title={dynDay ? `动态 · ${dynDay.timeline_day}` : '动态'}
        open={dynDay !== null}
        onCancel={() => setDynDay(null)}
        footer={null}
        width={520}
      >
        {dynDay && (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 10, fontSize: 13.5, lineHeight: 1.7 }}>
            <div>
              <div style={{ color: 'var(--text-tertiary)', fontSize: 12 }}>当日摘要</div>
              <div>{dynDay.timeline_summary?.trim() || '—'}</div>
            </div>
            <div>
              <div style={{ color: 'var(--text-tertiary)', fontSize: 12 }}>关键人</div>
              <div>{dynDay.key_owner?.trim() || '—'}</div>
            </div>
          </div>
        )}
      </Modal>
    </div>
  )
}

// dhtmlxGantt link type 映射："0"→FS "1"→SS "2"→FF "3"→SF
function mapLinkType(type: string): string {
  const map: Record<string, string> = { '0': 'FS', '1': 'SS', '2': 'FF', '3': 'SF' }
  return map[type] || 'FS'
}
