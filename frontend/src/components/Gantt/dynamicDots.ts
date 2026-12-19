/**
 * 甘特「动态信息」行自绘竖条刻度块（批 甘特动态行交互优化-2026-12-18 T1/T2；先批
 * 决策库数据入项目视图-2026-12-18 T5 的形态改造——行级锚定、重绘时机、点击回调链全部沿用）。
 *
 * 定位：x = gantt.posFromDate(new Date(timeline_day))（todayMarker 同款已验证 API 形态，
 * 传 Date 对象；列内插值使任何两日中心距 > 0）；y 锚定动态行的行节点
 * （.gantt_task_row[data-task-id=<动态行 id>]）——社区版行节点携带 task_attribute
 * （dhtmlxgantt.js tooltip 选择器 "[task_attribute]:not(.gantt_task_row)" 的排除子句实证）。
 * 刻度块 append 进动态行节点：随行纵向滚动、随时间轴横向滚动，对准关系由行级锚定天然保持。
 *
 * 形态与防误触（用户选型 B 竖条刻度）：每已确认日一块竖条，列起点锚定水平居中；块宽按相邻块
 * 中心距双向包络 w = max(4, min(20, min(gapL, gapR) − 4))——缝下限 4px 构造不干涉
 * （日尺度 w 恒 20 缝 ≥10；周尺度 w ≈7 缝 ≈4；月尺度 w 4 缝 0 贴邻物理上限，边界靠描边分辨）；
 * 块高 26px 居行中（row_height 36 上下各 5px）。命中体 = 视觉体本身（无隐形扩区），
 * 块缝区命中落到行背景 = 平移起手区或无操作，永不落到邻块。
 *
 * 重绘时机（GanttChart 接线）：初始渲染 + onGanttRender（渲染兜底）+ onGanttScroll
 * （滚动驱动行节点重建——smart_rendering 下滚动重建行 DOM 不经 onGanttRender，
 * 设计 §3.2 实施轮必核实点按既定授权补滚动驱动触发，仍在行级锚定路内）。
 * smart_rendering 虚拟渲染：动态行滚出视口 → 行节点被移除 → 刻度块随之消失（零残留）；
 * 滚回视口 → 行节点重建 → 重绘时机重建刻度块。
 *
 * 点击（AC7）：刻度块 click 阻止冒泡（不进 dhtmlx 任务条/行点击链，不触发阶段编辑面板），
 * 经模块级回调交 GanttChart 弹 antd Modal 展示该日摘要 + 关键人（邮件主题与确认人不展示）。
 * 样式见 gantt.css（.pm-dynamic-dot，--gantt-dyn 族半透明青面深浅双主题适配）。
 */
import type { GanttDynamicDay } from '../../types'

// 刻度块点击回调（GanttChart init 时注入；组件卸载时置 null，防悬挂引用）
let _clickHandler: ((day: GanttDynamicDay) => void) | null = null

export function setDynamicDotClickHandler(handler: ((day: GanttDynamicDay) => void) | null) {
  _clickHandler = handler
}

/** 在动态信息行的行节点内自绘全部已确认日竖条刻度块（行节点不存在 = 行不可见，零绘制零残留）。 */
export function drawDynamicDots(gantt: any, container: HTMLElement, dynamicRowId: number, days: GanttDynamicDay[]) {
  container.querySelectorAll('.pm-dynamic-dot').forEach((el) => el.remove())
  if (!dynamicRowId || !Array.isArray(days) || days.length === 0) return

  const attr = gantt.config.task_attribute || 'data-task-id'
  const rowNode = container.querySelector(
    `.gantt_task_row[${attr}="${dynamicRowId}"]`,
  ) as HTMLElement | null
  if (!rowNode) return

  // 逐日取列内插值 x（posFromDate 收 Date 对象：YYYY-MM-DD → 当日列），按 x 升序后量邻块中心距
  const positioned: { day: GanttDynamicDay; x: number }[] = days
    .map((day) => ({ day, x: gantt.posFromDate(new Date(day.timeline_day)) }))
    .filter((it) => typeof it.x === 'number' && !isNaN(it.x))
    .sort((a, b) => a.x - b.x)

  for (let i = 0; i < positioned.length; i++) {
    const { day, x } = positioned[i]
    // 块宽包络（防误触的构造保证）：w = max(4, min(20, min(gapL, gapR) − 4))，缝下限 4px；
    // 端块单侧无邻 → 该侧 gap 取 Infinity（min 退化为单侧距离）；唯一块 w 落基准宽 20
    const gapL = i > 0 ? x - positioned[i - 1].x : Infinity
    const gapR = i < positioned.length - 1 ? positioned[i + 1].x - x : Infinity
    const w = Math.max(4, Math.min(20, Math.min(gapL, gapR) - 4))
    const block = document.createElement('div')
    block.className = 'pm-dynamic-dot'
    block.style.left = `${x}px`
    block.style.width = `${w}px` // CSS 基准宽 20px 被逐块内联覆写（邻距包络）
    block.dataset.day = day.timeline_day
    block.title = day.timeline_day
    block.addEventListener('click', (e) => {
      e.stopPropagation()
      e.preventDefault()
      _clickHandler?.(day)
    })
    rowNode.appendChild(block)
  }
}

/** 清除刻度块 + 解绑点击回调（组件卸载清理；gantt.clearAll 移除行节点时刻度块随之消失，此处兜容器级残留）。 */
export function clearDynamicDots(container: HTMLElement | null) {
  container?.querySelectorAll('.pm-dynamic-dot').forEach((el) => el.remove())
  _clickHandler = null
}
