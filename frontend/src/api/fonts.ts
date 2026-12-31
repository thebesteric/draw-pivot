import { api, errorMessage } from './index'

/** 字体归属编号用于修改本范围的记录，物理文件编号不传递到浏览器。 */
export interface CadFont {
  id: string
  file_name: string
  font_type: string
  size_bytes: number
  sha256: string
  scope_type: 'SYSTEM' | 'USER'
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
function endpoint(personal: boolean) {
  return personal ? '/me/cad-fonts' : '/cad-fonts'
}

/** 按当前视图加载目录，个人接口附带只读的系统项。 */
export async function listFonts(signal: AbortSignal, personal: boolean): Promise<Library> {
  if (personal) return (await api.get<Library>(endpoint(true), { signal })).data
  return { items: (await api.get<CadFont[]>(endpoint(false), { signal })).data, used_bytes: 0, quota_bytes: 0 }
}

/** 逐个上传，返回整批经过服务器确认的成功数及失败原因。 */
export async function uploadFonts(files: File[], personal: boolean, confirmed: boolean) {
  const messages: string[] = []
  let added = 0
  for (const file of files) {
    const form = new FormData()
    form.append('file', file)
    form.append('license_confirmed', String(confirmed))
    try {
      await api.post<CadFont>(endpoint(personal), form, { timeout: 90000 })
      messages.push(file.name + ' 已登记')
      added++
    } catch (cause) {
      messages.push(file.name + ' · ' + errorMessage(cause))
    }
  }
  return { added, messages }
}

/** 仅修改指定范围内的绑定。 */
export async function setFont(font: CadFont, enabled: boolean, personal: boolean) {
  return (await api.put<CadFont>(endpoint(personal) + '/' + font.id,
    { is_enabled: enabled, license_confirmed: enabled }, { timeout: 30000 })).data
}

/** 个人删除接口不能删除系统目录项。 */
export async function removeFont(font: CadFont) {
  await api.delete(endpoint(true) + '/' + font.id)
}
