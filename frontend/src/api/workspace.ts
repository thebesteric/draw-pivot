import axios from 'axios'
import { api } from './index'
import type { Drawing } from '../types/cad'
import type { Page } from '../types/project'
import type { Category, HistoryPage, Message, MessageDraft, ProjectFile } from '../types/workspace'

/** 按项目与文件编号读取受保护的预检报告和 SVG 底图。 */
export async function previewDrawing(projectId: string, fileId: string, signal: AbortSignal, systemFontsOnly = false) {
  const params = systemFontsOnly ? { system_fonts_only: true } : undefined
  return (await api.get<Drawing>(`/projects/${projectId}/files/${fileId}/preview`, { timeout: 180000, signal, params })).data
}

/** 按上传时间倒序加载一页资料。 */
export async function listFiles(id: string, page: number, signal: AbortSignal) {
  return (await api.get<Page<ProjectFile>>(`/projects/${id}/files`, { params: { page, page_size: 12 }, signal })).data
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
export async function readFile(id: string, file: ProjectFile, signal?: AbortSignal): Promise<Blob> {
  try {
    return (await api.get<Blob>(`/projects/${id}/files/${file.id}`, {
      responseType: 'blob', timeout: 180000, signal,
    })).data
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
