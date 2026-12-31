import type { AxiosResponse } from 'axios'

/** 仅保存在当前页面内存中，文件正文和版本标记一起淘汰。 */
interface Entry {
  value: unknown
  tag: string
  bytes: number
  expires: number
}

const entries = new Map<string, Entry>()
const pending = new Map<string, symbol>()
// 桌面端可同时保留两份接近默认 40 MiB 上限的图纸，窄屏设备减少内存占用。
const budget = (window.matchMedia('(max-width: 650px)').matches ? 128 : 256) * 1024 ** 2
let used = 0
let generation = 0

/** 退出、换号、改密时清理当前会话，阻止迟到请求把旧账号的数据写回。 */
export function clearPreviewCache() {
  generation++
  entries.clear()
  pending.clear()
  used = 0
}

/** 删除单个附件，同时释放它占用的预算。 */
function remove(key: string) {
  used -= entries.get(key)?.bytes ?? 0
  entries.delete(key)
}

/** 每次打开都向服务端验证权限和版本，只有 304 才复用会话中的旧内容。 */
export async function validatedPreview<T>(
  key: string, signal: AbortSignal, refresh: boolean,
  request: (tag?: string) => Promise<AxiosResponse<T>>,
): Promise<T> {
  const session = generation
  const id = Symbol()
  pending.set(key, id)
  const now = Date.now()
  for (const [name, entry] of entries) if (entry.expires <= now) remove(name)
  if (refresh) remove(key)
  const previous = entries.get(key)
  try {
    const result = await request(previous?.tag)
    if (signal.aborted || session !== generation) throw new Error('Preview request is no longer active.')
    if (result.status === 304 && !previous) throw new Error('Missing validated preview.')
    const value = result.status === 304 ? previous!.value as T : result.data
    if (pending.get(key) !== id) return value
    remove(key)
    const tag = result.headers.etag
    // 图纸反序列化后包含大量对象，按传输前 JSON 字节数的三倍估算占用。
    const bytes = result.status === 304 ? previous!.bytes
      : value instanceof Blob ? value.size : Number(result.headers['x-preview-bytes']) * 3
    if (typeof tag === 'string' && bytes > 0 && bytes <= budget) {
      while (entries.size && (used + bytes > budget || entries.size >= 24)) remove(entries.keys().next().value!)
      entries.set(key, { value, tag, bytes, expires: previous && result.status === 304
        ? previous.expires : Date.now() + 15 * 60 * 1000 })
      used += bytes
    }
    return value
  } catch (cause) {
    if (pending.get(key) === id && !signal.aborted) remove(key)
    throw cause
  } finally {
    if (pending.get(key) === id) pending.delete(key)
  }
}
