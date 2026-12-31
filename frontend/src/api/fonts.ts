import { api, errorMessage } from './index'

/** 字体归属编号用于修改本范围的记录，物理文件编号不传递到浏览器。 */
export interface CadFont {
  id: string
  file_name: string
  font_type: string
  size_bytes: number
  sha256: string
  scope_type: 'SYSTEM' | 'USER' | 'PROJECT'
  source: 'local' | 'upload'
  license_confirmed: boolean
  is_enabled: boolean
  is_blocked: boolean
}

/** 当前可见目录及个人容量，系统目录不显示配额。 */
interface Library {
  items: CadFont[]
  used_bytes: number
  quota_bytes: number
}

/** 根据页面选择服务端目录，用户编号由登录会话确认。 */
function endpoint(personal: boolean, projectId?: string) {
  if (projectId) return '/projects/' + projectId + '/cad-fonts'
  return personal ? '/me/cad-fonts' : '/cad-fonts'
}

/** 按当前视图加载目录，个人接口附带只读的系统项。 */
export async function listFonts(signal: AbortSignal, personal: boolean, projectId?: string): Promise<Library> {
  if (personal || projectId) return (await api.get<Library>(endpoint(personal, projectId), { signal })).data
  return { items: (await api.get<CadFont[]>(endpoint(false), { signal })).data, used_bytes: 0, quota_bytes: 0 }
}

/** 逐个上传，返回整批经过服务器确认的成功数及失败原因。 */
export async function uploadFonts(files: File[], personal: boolean, confirmed: boolean, projectId?: string) {
  const messages: string[] = []
  let added = 0
  for (const file of files) {
    const form = new FormData()
    form.append('file', file)
    form.append('license_confirmed', String(confirmed))
    try {
      await api.post<CadFont>(endpoint(personal, projectId), form, { timeout: 90000 })
      messages.push(file.name + ' 已登记')
      added++
    } catch (cause) {
      messages.push(file.name + ' · ' + errorMessage(cause))
    }
  }
  if (added) notifyFontChange()
  return { added, messages }
}

/** 仅修改指定范围内的绑定。 */
export async function setFont(font: CadFont, enabled: boolean, personal: boolean, projectId?: string) {
  const changed = (await api.put<CadFont>(endpoint(personal, projectId) + '/' + font.id,
    { is_enabled: enabled, license_confirmed: enabled }, { timeout: 30000 })).data
  notifyFontChange()
  return changed
}

/** 按项目或个人目录删除归属，系统目录不提供删除接口。 */
export async function removeFont(font: CadFont, projectId?: string) {
  await api.delete(endpoint(true, projectId) + '/' + font.id)
  notifyFontChange()
}

export type FontBatchAction = 'confirm_license' | 'enable' | 'disable' | 'delete'

/** 批量处理单条失败明细。 */
export interface FontBatchFailure {
  id: string
  file_name: string | null
  code: string
  message: string
}

/** 批量字体操作的聚合结果，便于前端统一展示成功与失败明细。 */
export interface FontBatchResult {
  succeeded: CadFont[]
  deleted_ids: string[]
  failed: FontBatchFailure[]
}

/** 批量确认授权、启用、停用或删除所选字体，并在有变更时通知已打开的图纸复核版本。 */
export async function batchFonts(
  fontIds: string[],
  action: FontBatchAction,
  options: { licenseConfirmed?: boolean; alsoEnable?: boolean },
  personal: boolean,
  projectId?: string,
): Promise<FontBatchResult> {
  const result = (await api.post<FontBatchResult>(
    endpoint(personal, projectId) + '/batch',
    {
      font_ids: fontIds,
      action,
      license_confirmed: options.licenseConfirmed ?? false,
      also_enable: options.alsoEnable ?? true,
    },
    { timeout: 120000 },
  )).data
  if (result.succeeded.length || result.deleted_ids.length) notifyFontChange()
  return result
}

export const fontChangeKey = 'draw-pivot:font-change'

/** 只发送变更信号，其他页面按自己的授权重新查询，不在浏览器存储字体或项目数据。 */
function notifyFontChange() {
  window.dispatchEvent(new Event(fontChangeKey))
  try {
    localStorage.setItem(fontChangeKey, String(Date.now()))
  } catch { /* 禁用本地存储时仍通过页面激活与定时复核同步。 */ }
}

/** 按当前用户和预览模式读取有效字体版本，跨设备同步时无需传输图纸。 */
export async function fontRevision(projectId: string, systemOnly: boolean, signal: AbortSignal) {
  return (await api.get<string>(endpoint(false, projectId) + '/revision', {
    signal, params: { system_fonts_only: systemOnly }, timeout: 12000,
  })).data
}
