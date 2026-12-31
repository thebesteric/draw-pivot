import { api } from './index'
import type { Page, Project, ProjectDetail, ProjectEvent, ProjectPage, ProjectQuery } from '../types/project'

/** 一次取回项目页、跨页统计及待办，筛选改变时统一取消旧查询。 */
export async function listProjects(params: ProjectQuery, signal: AbortSignal) {
  return (await api.get<ProjectPage>('/projects', { params, signal })).data
}

/** 仅在用户明确提交名称时新建项目。 */
export async function createProject(name: string) {
  return (await api.post<ProjectDetail>('/projects', { name })).data
}

/** 按项目编号读取详情，不触发任何写入。 */
export async function getProject(id: string, signal: AbortSignal) {
  return (await api.get<ProjectDetail>(`/projects/${encodeURIComponent(id)}`, { signal })).data
}

/** 更新项目时携带打开操作窗口时的版本，避免覆盖他人的修改。 */
export async function updateProject(project: Project, changes: { name: string } | { is_completed: boolean }) {
  return (await api.patch<ProjectDetail>(`/projects/${project.id}`, {
    expected_version: project.version,
    ...changes,
  })).data
}

/** 按时间倒序查询单个项目的完成状态历史。 */
export async function listProjectEvents(id: string, page: number, signal: AbortSignal) {
  return (await api.get<Page<ProjectEvent>>(`/projects/${encodeURIComponent(id)}/events`, {
    params: { page, page_size: 5 }, signal,
  })).data
}
