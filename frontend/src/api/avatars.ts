import { api } from './index'
import type { User } from '../types/rbac'

const ALLOWED_TYPES = new Set(['image/png', 'image/jpeg', 'image/webp'])
const ALLOWED_EXTS = /\.(png|jpe?g|webp)$/i
const MAX_AVATAR_BYTES = 2 * 1024 * 1024

const avatarUrls = new Map<string, string>()
const inflight = new Map<string, Promise<string | null>>()

/** 在上传前做本地格式和大小校验，提前给出清晰中文提示。 */
export function validateAvatarFile(file: File): string | null {
  if (!ALLOWED_TYPES.has(file.type) && !ALLOWED_EXTS.test(file.name)) {
    return '仅支持 PNG、JPG 或 WebP 格式的图片'
  }
  if (file.size === 0) return '不能上传空文件'
  if (file.size > MAX_AVATAR_BYTES) return '头像图片不能超过 2 MiB'
  return null
}

/** 通过 Bearer 鉴权拉取用户头像并按头像标识做内存级复用，避免重复下载。 */
export async function loadAvatarUrl(userId: string, avatarKey: string): Promise<string | null> {
  const cacheKey = `${userId}:${avatarKey}`
  const cached = avatarUrls.get(cacheKey)
  if (cached) return cached
  const pending = inflight.get(cacheKey)
  if (pending) return pending

  const task = api
    .get<Blob>(`/users/${userId}/avatar`, {
      params: { v: avatarKey },
      responseType: 'blob',
      timeout: 15000,
    })
    .then(({ data }) => {
      const objectUrl = URL.createObjectURL(data)
      avatarUrls.set(cacheKey, objectUrl)
      return objectUrl
    })
    .catch(() => null)
    .finally(() => {
      inflight.delete(cacheKey)
    })
  inflight.set(cacheKey, task)
  return task
}

/** 退出登录或切换会话时释放全部头像对象地址，避免跨账号残留。 */
export function clearAvatarCache() {
  for (const url of avatarUrls.values()) {
    URL.revokeObjectURL(url)
  }
  avatarUrls.clear()
  inflight.clear()
}

/** 当前用户自助上传或更换头像，立即生效。 */
export async function uploadMyAvatar(file: File): Promise<User> {
  const form = new FormData()
  form.append('file', file)
  return (await api.put<User>('/auth/me/avatar', form, { timeout: 30000 })).data
}

/** 当前用户清除自定义头像，恢复默认首字徽章。 */
export async function deleteMyAvatar(): Promise<User> {
  return (await api.delete<User>('/auth/me/avatar')).data
}

/** 管理员为指定用户上传或更换头像。 */
export async function uploadUserAvatar(userId: string, file: File): Promise<User> {
  const form = new FormData()
  form.append('file', file)
  return (await api.put<User>(`/users/${userId}/avatar`, form, { timeout: 30000 })).data
}

/** 管理员清除指定用户头像。 */
export async function deleteUserAvatar(userId: string): Promise<User> {
  return (await api.delete<User>(`/users/${userId}/avatar`)).data
}
