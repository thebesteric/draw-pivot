/** 服务端分页结果，total 为当前查询可见的记录总数。 */
export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

/** 项目图册的名称、阶段和完成标记均可独立组合。 */
export interface ProjectQuery {
  page: number
  page_size: number
  q?: string
  is_completed?: boolean
  stage?: string
}

/** 分组统计覆盖名称搜索范围，待办按当前筛选跨页查找。旧版接口省略两项汇总。 */
export interface ProjectPage extends Page<Project> {
  groups?: { stage: string; is_completed: boolean; count: number }[]
  attention?: Project[]
}

/** 项目列表及详情共用的摘要，版本号用于并发校验。 */
export interface Project {
  id: string
  owner_id: string
  name: string
  can_edit: boolean
  stage: string
  active_revision_id: string | null
  is_completed: boolean
  version: number
  open_question_count: number
  has_main_dwg?: boolean
  created_at: string
  updated_at: string
  last_activity_at: string
}

/** 项目中等待设计师回复的问题。 */
export interface PendingQuestion {
  id: string
  revision_id: string
  prompt: string
  is_blocking: boolean
}

/** 进入项目时加载的完整信息。 */
export interface ProjectDetail extends Project {
  open_questions: PendingQuestion[]
  material_counts?: Record<string, number>
}

/** 标记完成或重新打开时产生的状态变更记录。 */
export interface ProjectEvent {
  id: string
  project_id: string
  was_completed: boolean
  is_completed: boolean
  created_at: string
  created_by: string | null
}

export type ProjectAction = { kind: 'create' } | { kind: 'rename' | 'toggle'; project: Project }
