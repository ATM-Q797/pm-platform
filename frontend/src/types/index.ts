// 与后端 Pydantic schema 一一对应的 TypeScript 类型定义

// 市场区域（与 docs/项目填报模板.xlsx 下拉一致；「海外通用」= 跨区域兜底，用户 2026-08-28）
export const MARKET_OPTIONS = [
  '拉美区', '西欧区', '东欧区', '中东区', '亚太区', '土耳其区', '非洲区', '北美区', 'OEM业务部', '海外通用',
]

// 列表筛选持久化键名（用户 2026-10-26：返回列表不重置、刷新才重置）——
// 单独放 types/index.ts：App.tsx 清理监听与 ProjectListPage 读写共用一份常量（评审 🟡#1），
// 且避免 App 静态导入页面模块破坏 ProjectListPage 的懒加载分包。
export const PROJECT_LIST_FILTERS_KEY = 'pm_project_list_filters'
export const PROJECT_LIST_SEARCH_KEY = 'pm_project_list_search'
// 「我的关注」视图选择（用户 2026-11-04 批复副板块）；刷新**不重置**——视图是习惯性入口而非筛选条件，
// 刷新后回到全部项目反而需要重新点一次。有意不走 App.tsx 刷新清除（与筛选的「刷新才重置」契约不同）。
export const PROJECT_LIST_VIEW_KEY = 'pm_project_list_view'
export const REPORT_FILTERS_KEY = 'pm_report_filters'
export const REPORT_SEARCH_KEY = 'pm_report_search'

export const MARKET_OPTION_ITEMS = MARKET_OPTIONS.map((m) => ({ value: m, label: m }))

// ---------- 项目 ----------
export interface Project {
  id: number
  code: string
  category: string // 新需求/量产升级/定制/改造
  name: string
  owner: string
  market: string // 销售区域（拉美区/西欧区/...）
  status: string // 未开始/进行中/已完成/搁置（PROJECT_SHELVE §2.1）
  priority?: string | null // 高/中/低
  plan_start?: string | null // YYYY-MM-DD
  plan_end?: string | null
  template_id?: number | null
  remark?: string | null
  is_special?: boolean // 专项项目标记（SPECIAL_PROJECT §一）
  managed_by?: number | null // 项目负责人 user_id
  created_by?: number | null // 创建者 user_id
  created_at?: string | null
  updated_at?: string | null
  template?: { id: number; name: string; category: string } | null
  phases?: Phase[]
  is_favorite?: boolean // 当前用户是否关注（置顶）
  health?: HealthStatus | null // 健康度随行（8-2 规则灯，仅列表接口填充；搁置/专项 → null，显示「—」）
}

export interface ProjectDetail extends Project {
  dependencies?: Dependency[]
}

export interface ProjectCreate {
  code?: string // 系统自动生成（连续整数），可不传
  category: string
  name: string
  owner: string
  market: string
  status?: string
  priority?: string | null
  plan_start?: string | null
  plan_end?: string | null
  template_id?: number | null
  remark?: string | null
  is_special?: boolean // 专项项目标记（SPECIAL_PROJECT §一）
  managed_by?: number | null // 项目负责人 user_id
}

export type ProjectUpdate = Partial<ProjectCreate>

// ---------- 项目健康度（8-2 规则灯，PHASE8_PLAN §二；口径唯一来源 backend health_score.py，前端零计算只展示） ----------

export interface HealthFact {
  kind: string // delay（阶段逾期）| conflict（资源冲突）| nodata（无法判定）| clear（无风险）
  phrase: string // 主因短语：1个阶段逾期16天 / 资源冲突3对
  detail: string // 事实清单行（带对象名）：阶段「XX」逾期 N 天（plan_end YYYY-MM-DD）
  severity: number // 2=红（逾期 ≥7 天）1=黄（逾期 1–6 天 / 冲突 ≥3 对）0=不触发档位
}

export interface HealthStatus {
  band: 'green' | 'yellow' | 'red' | 'gray' // 绿正常/黄关注/红风险/灰未评估（规则灯，无分数）
  reason: string // 主因短语（取最严重事实；列表列/弹窗行直接显示）
  facts: HealthFact[]
  disclaimer?: string // 固定文案「本评级为项目状态参考，不构成绩效考核」（考核防火墙）
}

// 风险分析弹窗行（8-2 规则灯）：主因短语随行，点击行跳项目详情
export interface ProjectHealthSummary {
  project_id: number
  project_name: string
  owner: string
  status: string
  band: 'red' | 'yellow'
  reason: string // 主因短语（如 1个阶段逾期16天）
  overdue_days: number // 最长逾期天数（排序键：红档在前、逾期久在前）
}

// ---------- 阶段 ----------
export interface Phase {
  id: number
  project_id: number
  phase_type: string
  name: string
  sequence: number
  plan_start?: string | null
  plan_end?: string | null
  actual_start?: string | null
  actual_end?: string | null
  status: string // 未开始/进行中/已完成/延期/搁置
  progress: number // 0-100
  rework_count: number
  remark?: string | null
  assignees?: Resource[]
}

export interface PhaseCreate {
  phase_type: string
  name: string
  sequence: number
  plan_start?: string | null
  plan_end?: string | null
  actual_start?: string | null
  actual_end?: string | null
  status?: string
  progress?: number
  remark?: string | null
  assignee_ids?: number[]
  depends_on_phase_ids?: number[]
  depended_by_phase_ids?: number[]
}

export type PhaseUpdate = Partial<PhaseCreate>

// ---------- 依赖 ----------
export interface Dependency {
  id: number
  from_phase_id: number
  to_phase_id: number
  type: string // FS/SS/FF/SF
  lag_days: number
}

export interface DependencyCreate {
  from_phase_id: number
  to_phase_id: number
  type?: string
  lag_days?: number
}

// ---------- 资源 ----------
export interface Resource {
  id: number
  name: string
  role?: string | null
  department?: string | null
  created_at?: string | null
}

export interface WorkloadItem {
  project_id: number
  project_name: string
  phase_id: number
  phase_name: string
  plan_start: string | null
  plan_end: string | null
  status: string | null
  period: (string | null)[]
  remark?: string | null // 阶段备注（甘特悬浮显示，SPECIAL_PROJECT §五）
}

export interface ResourceWorkload {
  resource: { id: number; name: string; role: string | null }
  workloads: WorkloadItem[]
}

// ---------- 资源负载热力矩阵（RESOURCE_HEATMAP §2.1） ----------

/** 冲突对详情（CONFLICT_MODEL_V2 评审处置 #2）：对方阶段/项目/重叠天数一次到位 */
export interface ConflictDetail {
  phase_a_id: number // 归一化：小 id 在前
  phase_b_id: number
  partner_name: string // 对方项目名
  partner_phase_name: string // 对方阶段名
  overlap_days: number
  overlap_start: string // 重叠窗口起止（消除影响范围提示，用户问题 1）
  overlap_end: string
}

export interface HeatmapCellPhase {
  phase_id: number
  project_id: number
  project_name: string
  phase_name: string
  start: string // YYYY-MM-DD（plan 优先，仅实际日期阶段为 actual）
  end: string
  status: string | null
  conflict: boolean // 该人员视角真实冲突（检测剩余对，CONFLICT_MODEL_V2 §2.2）
  conflict_details: ConflictDetail[] // 该阶段该人员全部冲突对（每对一行独立消除）；无冲突为空数组
}

export interface HeatmapPerson {
  resource_id: number
  name: string
  role: string | null
  peak_parallel: number // 窗口内最大同时活跃数（扫描线）
  active_phases: number // 窗口内活跃阶段总数
  cells: number[] // 每周期相交活跃阶段数
  cell_phases: (HeatmapCellPhase[] | null)[]
}

export interface HeatmapIdlePerson {
  resource_id: number
  name: string
  role: string | null
}

export interface ResourceHeatmap {
  start_date: string
  end_date: string
  granularity: 'week' | 'month'
  columns: string[] // 每周期起始日
  people: HeatmapPerson[]
  idle_people: HeatmapIdlePerson[]
}

// ---------- 模板 ----------
export interface Template {
  id: number
  name: string
  category: string
  description?: string | null
  created_at?: string | null
}

// ---------- 甘特图数据（dhtmlxGantt 格式）----------
export interface GanttDynamicDay {
  timeline_day: string // YYYY-MM-DD（刻度块定位锚）
  timeline_summary?: string | null
  key_owner?: string | null
  mail_subject?: string | null
  decided_at?: string | null
  decided_by?: string | null
}

export interface GanttTask {
  id: number
  text: string
  start_date: string // YYYY-MM-DD
  duration: number
  progress: number
  parent: number
  type: string // "project" | "task"
  open?: boolean
  rework_count?: number | null
  remark?: string | null // 阶段备注（甘特悬浮显示，SPECIAL_PROJECT §五）
  // 总览甘特扩展字段（仅 /projects/overview-gantt 赋值；单项目甘特端点不赋值，
  // 序列化多出 4 个 null 键，additive 无语义变化——与 backend schemas/project.py 同口径）
  status?: string | null // 阶段状态（着色依赖）
  owner_name?: string | null // 项目行：负责人姓名
  assignee_names?: string | null // 阶段行：参与人姓名
  project_id?: number | null // 行归属项目 id（点击跳详情用）
  // 动态信息行扩展（仅单项目甘特 build_gantt 注入的动态行携带，决策库已确认日详情；
  // 总览/资源甘特不消费，序列化 null 同 additive 先例——与 backend schemas/project.py 同口径）
  dynamic_days?: GanttDynamicDay[] | null
  // 动态行聚合排除标记（仅动态行 True；dhtmlx 项目行子行日期聚合按 unscheduled 排除——
  // 与 backend schemas/project.py 同口径 additive）
  unscheduled?: boolean | null
}

// 项目视图动态读数（US1 概览「最新动态」行数据源；无数据 → 空形状）
export interface ProjectDynamics {
  latest_dynamic: string
  days: GanttDynamicDay[]
}

export interface GanttLink {
  id: number
  source: number
  target: number
  type: string // "0"=FS "1"=SS "2"=FF "3"=SF
  lag: number
}

export interface GanttData {
  data: GanttTask[]
  links: GanttLink[]
}

// ---------- 导入报告 ----------
export interface ImportError {
  row: number
  sheet: string
  field: string
  message: string
}

export interface ImportReport {
  total_rows: number
  projects_imported: number
  phases_imported: number
  resources_created: number
  errors: ImportError[]
  warnings: ImportError[]
  // 合并模式统计（替换模式为 0）
  projects_created: number
  projects_updated: number
  phases_created: number
  phases_updated: number
  pending_link_phases: { project_name: string; phase_name: string }[]
}

// 导入前差异报告（预览）
export interface ImportPreview {
  existing: { projects: number; phases: number; resources: number }
  incoming: { projects: number; phases: number }
  match: { matched: number; new: number; missing: number }
  errors: ImportError[]
  warnings: ImportError[]
  projects_preview: { name: string; market: string; category: string; phases: number }[]
  // 合并模式明细
  created_projects: { name: string; market: string; category: string; phases: number }[]
  updated_projects: { name: string; market: string; category: string; phases: number }[]
  kept_count: number
  phases_created: number
  phases_updated: number
  pending_link_phases: { project_name: string; phase_name: string }[]
}

// ---------- 首页看板 ----------
export interface StatusCount {
  status: string
  count: number
}

export interface DelayedProject {
  id: number
  code: string
  name: string
  owner: string
  market: string
  status: string
  plan_end: string | null
  overdue_days: number
  due_phases: string[] // 该项目内已逾期的活跃阶段名（看板今日聚焦展示）
}

export interface ReworkPhase {
  phase_id: number
  phase_name: string
  project_id: number
  project_name: string
  rework_count: number
}

// T5：阶段级延期 / 即将到期（看板）
export interface DelayedPhase {
  phase_id: number
  phase_name: string
  project_id: number
  project_name: string
  overdue_days: number
}

export interface DueSoonPhase {
  phase_id: number
  phase_name: string
  project_id: number
  project_name: string
  days_left: number
}

// T4：资源冲突
export interface ConflictPair {
  phase_a_id: number
  phase_a_name: string
  project_a_id: number
  project_a_name: string
  phase_b_id: number
  phase_b_name: string
  project_b_id: number
  project_b_name: string
  overlap_days: number
  overlap_start: string // 重叠窗口起止（消除影响范围提示，用户问题 1）
  overlap_end: string
}

export interface ResourceConflict {
  resource_id: number
  resource_name: string
  conflicts: ConflictPair[]
}

// 冲突手动消除记录（CONFLICT_MODEL_V2 §2.3）
export interface ConflictOverride {
  id: number
  resource_id: number
  phase_id: number
  reason: string
  created_by: number | null
  created_at: string | null
}

export interface DashboardStats {
  total_projects: number
  active_projects: number
  delayed_count: number
  total_phases: number
  project_status: StatusCount[]
  phase_status: StatusCount[]
  delayed_projects: DelayedProject[]
  total_rework_count: number
  rework_phases: ReworkPhase[]
  // T5
  delayed_phases: DelayedPhase[]
  due_soon_phases: DueSoonPhase[]
  due_soon_count: number
  conflict_count: number
  // 8-1 数据看板增强（2026-11-04）
  risk_queue: RiskQueueItem[]
  snapshot_date: string | null // 数据截至（最新快照日期）；null = 无快照空态
  weekly_delta: WeeklyDelta | null // 6 卡环比（每周差分公式；null=无基期，键值 null=基期缺键——前端均显示「—」）
  risk_projects?: ProjectHealthSummary[] // 8-2 风险项目（黄/红档升序；旧版后端不返回 → undefined，读点统一走空数组兜底）
}

// 8-1 今日风险队列项（延期/即将到期/资源冲突三源合并去重，一行 = 一个风险事件）
export interface RiskQueueItem {
  project_id: number // 点行跳转目标（冲突行 = 冲突对 A 侧项目）
  project_name: string
  phase_name: string
  type: 'overdue' | 'due_soon' | 'conflict'
  severity: number // overdue=3；due_soon/conflict=2
  detail: string
  days: number // 逾期天数 / 剩余天数 / 重叠天数
}

// 8-1 看板环比键（2026-11-09 扩至 6 键：补进行中/返工；与后端 _CARD_DELTA_KEYS 同步）
export interface WeeklyDelta {
  projects_total: number | null
  active_projects: number | null
  delayed_projects: number | null
  due_soon_phases: number | null
  conflict_pairs: number | null
  total_rework_count: number | null
}

// ---------- 项目分析（PROJECT_ANALYSIS §3.3） ----------
// 快照存原子计数；比率/差分在前端按需计算

export interface AnalysisMetrics {
  active_projects?: number
  total_rework_count?: number
  projects_total?: number
  projects_by_status?: Record<string, number>
  delayed_projects?: number
  delayed_phases?: number
  delayed_days_p50?: number
  delayed_days_p90?: number
  due_soon_phases?: number
  conflict_pairs?: number
  active_people?: number
  peak_parallel_top3_avg?: number
  open_phases?: number
  completed_phases_total?: number
  shelved_total?: number
  // ---- 项目级扩展（四板块重构，用户 2026-10-26：统计聚焦项目级）----
  in_flight_projects?: number
  due_soon_projects?: number
  plan_days_too_long?: number
  plan_days_too_short?: number
  started_projects_total?: number
  completed_projects_total?: number
  projects_by_market?: Record<string, number>
  projects_by_category?: Record<string, number>
}

export interface TrendPoint {
  date: string // YYYY-MM-DD
  metrics: AnalysisMetrics
}

export interface WeeklyPoint {
  week_start: string // YYYY-MM-DD（周一锚点）
  metrics: AnalysisMetrics
  delta: Record<string, number> // _WEEKLY_DELTA_KEYS 5 键（3 累计量 + delayed_phases/conflict_pairs）；首周为 0
}

export interface AnalysisTrend {
  days: number
  daily: TrendPoint[]
  weekly: WeeklyPoint[]
}

export interface SnapshotRunResult {
  snapshot_date: string
  created: boolean
  metrics: AnalysisMetrics
}

// ---------- 8-3 项目趋势（PHASE8_PLAN §三；批次档 项目趋势-2026-11-10 §2） ----------

/** 项目趋势混合粒度点：日/周/月行统一形态，granularity 标记随点携带（缺口断开不补零） */
export interface ProjectTrendPoint {
  date: string // YYYY-MM-DD（日=快照日；周=周一锚点；月=月初）
  granularity: 'day' | 'week' | 'month'
  metrics: {
    plan_cum_pct: number | null // 计划累计完成度（快照时点定格值）
    actual_cum_pct: number | null // 实际累计完成度
    delayed_phases: number | null // 延期阶段数
    conflict_pairs: number | null // 冲突对数
  }
}

/** 三类事件点：延期红 / 冲突橙 / 计划变更蓝，hover 显明细 */
export interface ProjectTrendEvent {
  date: string // YYYY-MM-DD
  kind: 'delayed' | 'conflict' | 'plan_change'
  detail: string // hover 明细（如「2 个阶段延期」/「计划开始 10-01 → 10-05（张三）」）
}

/** 单项目趋势响应：搁置项目 frozen=true + frozen_date（冻结日），返回冻结前历史 */
export interface ProjectTrend {
  project_id: number | null // 被删项目（by-code 追溯路径）为 null
  project_code: string | null
  project_name: string | null
  days: number
  points: ProjectTrendPoint[]
  events: ProjectTrendEvent[]
  frozen: boolean
  frozen_date: string | null
}

// ---------- 用户与认证 ----------
export type UserRole = 'admin' | 'manager' | 'engineer' | 'viewer' | 'reporter'

export interface UserInfo {
  id: number
  username: string
  name: string
  role: UserRole
  is_active: boolean
  must_change_password: boolean
  resource_id?: number | null
  position?: string | null
  created_at?: string | null
}

// ---------- 信息填报（信息填报一期 §五/§六） ----------

/** 字段级 editable 标记（服务端 §3.2 判定，前端只做显示裁剪） */
export type EditableMap = Record<string, boolean>

export interface ReportPhaseRow {
  id: number
  phase_type: string
  name: string
  sequence: number
  plan_start?: string | null
  plan_end?: string | null
  actual_start?: string | null
  actual_end?: string | null
  status: string
  progress: number
  remark?: string | null
  assignees: Resource[]
  assignee_ids: number[]
  editable: EditableMap
  can_request_change: boolean
  has_pending: boolean
}

export interface ReportProjectItem {
  id: number
  code: string
  name: string
  category: string
  owner: string
  market: string
  status: string
  remark?: string | null
  managed_by?: number | null
  managed_by_name?: string | null
  progress: number | null // 名下阶段 progress 均值；无阶段 null（显示"—"）
  is_mine: boolean
  involved: boolean
  phase_count: number
  overdue: boolean
  due_soon: boolean
}

export interface ReportProjectDetail {
  id: number
  code: string
  name: string
  category: string
  owner: string
  market: string
  status: string
  remark?: string | null
  managed_by?: number | null
  managed_by_name?: string | null
  is_mine: boolean
  // 删除权限（用户 2026-10-29 需求 3）：仅项目负责人及管理员
  can_delete: boolean
  // 阶段增删权限（用户 2026-10-30 指令）：同一口径
  can_manage_phases?: boolean
  editable: EditableMap
  phases: ReportPhaseRow[]
}

export interface ReportPhaseInput {
  phase_type: string
  plan_start?: string | null
  plan_end?: string | null
  assignee_ids: number[]
}

export interface ReportProjectCreatePayload {
  code?: string | null // 留空/缺省 → 后端自动递增（用户 2026-10-29：编号可不填）
  category: string
  name: string
  market: string
  status: string
  remark?: string | null
  managed_by?: number | null
  phases: ReportPhaseInput[]
}

export interface ReportChangeProposal {
  old?: string | null
  new?: string | null
}

export interface ReportChangeRequestItem {
  id: number
  phase_id: number
  phase_name?: string | null
  project_id: number
  project_name?: string | null
  project_code?: string | null
  requester_name?: string | null
  proposed: Record<string, ReportChangeProposal>
  status: string
  review_comment?: string | null
  created_at?: string | null
}

export interface ReportMyChangeRequestItem {
  id: number
  phase_id: number
  phase_name?: string | null
  project_id: number
  project_name?: string | null
  proposed: Record<string, ReportChangeProposal>
  status: string // pending / approved / rejected
  invalidated?: boolean // 系统自动作废（区别于人工驳回）
  review_comment?: string | null
  reviewer_name?: string | null
  created_at?: string | null
  reviewed_at?: string | null
}

export interface ReportNotificationItem {
  id: number
  type: string
  title: string
  body?: string | null
  link?: string | null
  read_at?: string | null
  created_at?: string | null
}

/** 填报页角标计数（用户 2026-11-04 体验反馈） */
export interface ReportBadges {
  approvals: number // 待我审批的申请数
  mine: number // 我提交且仍在审批中的申请数
}

export interface ReportMeta {
  categories: string[]
  markets: string[]
  project_statuses: string[]
  phase_statuses: string[]
  phase_types: { value: string; label: string }[]
  users: { id: number; name: string; role: string }[]
  resources: { id: number; name: string; role: string | null }[]
  next_code: string
}
