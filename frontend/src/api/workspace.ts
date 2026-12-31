import axios from 'axios'
import { api } from './index'
import { validatedPreview } from './previewCache'
import type { Drawing } from '../types/cad'
import type { Page } from '../types/project'
import type { Category, HistoryPage, Message, MessageDraft, ProjectFile } from '../types/workspace'

/** 条件请求允许空正文的 304，手动刷新一律跳过已缓存的版本。 */
function previewOptions(signal: AbortSignal, refresh: boolean, tag?: string) {
  return {
    signal, timeout: 180000,
    headers: tag ? { 'If-None-Match': tag } : undefined,
    params: { refresh: refresh || undefined },
    validateStatus: (status: number) => status === 200 || status === 304,
  }
}

/** 按会话、项目、附件及字体模式隔离图纸预览，实际生效的字体由后端重新核对。 */
export async function previewDrawing(projectId: string, fileId: string, signal: AbortSignal, systemFontsOnly = false, refresh = false) {
  const url = `/projects/${projectId}/files/${fileId}/preview`
  return validatedPreview<Drawing>(url + '/' + systemFontsOnly, signal, refresh, tag => {
    const options = previewOptions(signal, refresh, tag)
    return api.get<Drawing>(url, { ...options, params: { ...options.params, system_fonts_only: systemFontsOnly || undefined } })
  })
}

/** 在整个项目内按用途筛选，再按上传时间倒序加载一页资料。 */
export async function listFiles(id: string, page: number, category: Category | undefined, signal: AbortSignal) {
  return (await api.get<Page<ProjectFile>>(`/projects/${id}/files`, { params: { page, page_size: 12, category }, signal })).data
}

/** 追加原件，浏览器根据表单内容设置上传边界。 */
export async function uploadFile(id: string, file: File, category: Category, progress: (value: number) => void) {
  const form = new FormData()
  form.append('file', file)
  form.append('category', category)
  return (await api.post<ProjectFile>(`/projects/${id}/files`, form, {
    timeout: 180000,
    onUploadProgress: event => progress(Math.floor((event.progress ?? 0) * 100)),
  })).data
}

/** 通过带认证的业务客户端获取二进制文件，失败时还原统一错误消息。 */
export async function readFile(id: string, file: ProjectFile, signal?: AbortSignal, refresh = false): Promise<Blob> {
  const url = `/projects/${id}/files/${file.id}`
  try {
    // 显式下载单独鉴权取原件，不用浏览器预览替代下载。
    if (!signal) return (await api.get<Blob>(url, { responseType: 'blob', timeout: 180000 })).data
    return await validatedPreview<Blob>(url + '/' + file.sha256, signal, refresh, tag =>
      api.get<Blob>(url, { ...previewOptions(signal, refresh, tag), responseType: 'blob' }))
  } catch (cause) {
    if (axios.isAxiosError(cause) && cause.response?.data instanceof Blob) {
      const blob = cause.response.data
      if (blob.type.includes('application/json')) cause.response.data = await blob.text().then(JSON.parse)
    }
    throw cause
  }
}

/** 查询最近一批项目留言，可按文件定位或按游标获取更早的消息。 */
export async function getHistory(id: string, signal: AbortSignal, before?: string, fileId?: string) {
  return (await api.get<HistoryPage>(`/projects/${id}/messages`, {
    params: { before, file_id: fileId }, signal,
  })).data
}

/** 保存项目留言和引用的原件编号。 */
export async function sendMessage(id: string, draft: MessageDraft) {
  return (await api.post<Message>(`/projects/${id}/messages`, draft)).data
}
