export const categories = {
  main_dwg: '主图',
  document: '文档',
  render: '效果图',
  supplement: '补充资料',
}
export type Category = keyof typeof categories

/** 服务端返回的原件元数据，同名文件通过编号区分。 */
export interface ProjectFile {
  id: string
  original_name: string
  category: Category
  size_bytes: number
  sha256: string
  created_by: string | null
  created_at: string
}

/** 单条项目对话，文件仅通过已授权的项目接口访问。 */
export interface Message {
  id: string
  sender_id: string | null
  sender_role: string
  created_by: string | null
  created_at: string
  content: string
  revision_id: string | null
  question_id: string | null
  files: ProjectFile[]
}

/** 由最早一条记录的编号继续向前翻阅历史。 */
export interface HistoryPage {
  items: Message[]
  has_more: boolean
}

/** 发送失败后重试仍使用同一个请求编号。 */
export interface MessageDraft {
  client_request_id: string
  content: string
  file_ids: string[]
}
