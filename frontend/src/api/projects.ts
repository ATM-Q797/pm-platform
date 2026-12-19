import client from './client'
import type { Project, ProjectCreate, ProjectUpdate, ProjectDetail, GanttData, HealthStatus, ProjectTrend, ProjectDynamics } from '../types'

export async function listProjects(params?: {
  status?: string
  category?: string
  market?: string
}): Promise<Project[]> {
  const { data } = await client.get<Project[]>('/projects', { params })
  return data
}

/** 专项项目列表（SPECIAL_PROJECT §4.3）：仅 admin/manager 可调，仅 is_special=true */
export async function listSpecialProjects(): Promise<Project[]> {
  const { data } = await client.get<Project[]>('/projects/special')
  return data
}

export async function getProject(id: number): Promise<ProjectDetail> {
  const { data } = await client.get<ProjectDetail>(`/projects/${id}`)
  return data
}

export async function createProject(payload: ProjectCreate): Promise<Project> {
  const { data } = await client.post<Project>('/projects', payload)
  return data
}

export async function updateProject(id: number, payload: ProjectUpdate): Promise<Project> {
  const { data } = await client.put<Project>(`/projects/${id}`, payload)
  return data
}

export async function deleteProject(id: number): Promise<void> {
  await client.delete(`/projects/${id}`)
}

export async function getProjectGantt(id: number): Promise<GanttData> {
  const { data } = await client.get<GanttData>(`/projects/${id}/gantt`)
  return data
}

export async function applyTemplate(projectId: number, templateId: number): Promise<Project> {
  const { data } = await client.post<Project>(`/projects/${projectId}/apply-template/${templateId}`)
  return data
}

export interface CriticalPathResult {
  critical_phase_ids: number[]
  total_duration: number
  path: string[]
}

export async function getCriticalPath(id: number): Promise<CriticalPathResult> {
  const { data } = await client.get<CriticalPathResult>(`/projects/${id}/critical-path`)
  return data
}

export async function setFavorite(id: number, favorited: boolean): Promise<void> {
  if (favorited) {
    await client.put(`/projects/${id}/favorite`)
  } else {
    await client.delete(`/projects/${id}/favorite`)
  }
}

/** 单项目健康度（8-2）：详情页用；搁置项目后端 409（前端 catch 后隐藏区块） */
export async function getProjectHealth(id: number): Promise<HealthStatus> {
  const { data } = await client.get<HealthStatus>(`/projects/${id}/health`)
  return data
}

/** 单项目动态读数（决策库已确认面，与 /api/process-data/archive 同源）：
 * 无已确认数据 → 空形状（latest_dynamic 空串、days 空列表）；调用方 catch 后隐藏区块（健康度同模式） */
export async function getProjectDynamics(id: number): Promise<ProjectDynamics> {
  const { data } = await client.get<ProjectDynamics>(`/projects/${id}/dynamics`)
  return data
}

/** 单项目进度趋势（8-3）：搁置项目返回冻结前历史（frozen=true）；专项 403（调用方 catch 隐藏区块） */
export async function getProjectTrend(id: number, days: 30 | 90 | 365): Promise<ProjectTrend> {
  const { data } = await client.get<ProjectTrend>(`/projects/${id}/trend`, { params: { days } })
  return data
}

/** 按编号查历史趋势（8-3 admin「历史项目」入口）：被删项目按编号寻址 */
export async function getProjectTrendByCode(code: string, days: 30 | 90 | 365): Promise<ProjectTrend> {
  const { data } = await client.get<ProjectTrend>(`/projects/by-code/${encodeURIComponent(code)}/trend`, { params: { days } })
  return data
}
