import axios from 'axios'
import { clearAvatarCache } from './avatars'
import { clearPreviewCache } from './previewCache'
import type { ProfileChangeRequest, Resource, SelfProfileResult, User } from '../types/rbac'

const options = { baseURL: '/api/v1', timeout: 10000 }
export const api = axios.create(options)
// 登录、刷新和退出使用独立客户端，避免认证请求被业务拦截器递归重试。
const authApi = axios.create(options)

/** 对应后端 agile.web.R，HTTP 状态和业务数据分别处理。 */
interface ApiResult<T> {
  code: number
  http_status: number
  succeed: boolean
  message: string
  data: T
  track_id: string | null
}

// 在自动重试之前统一取出业务数据，保留原始 HTTP 错误供认证和页面提示使用。
for (const client of [api, authApi]) {
  client.interceptors.response.use((response) => {
    // 鉴权下载直接返回原件字节，其他接口仍按统一结果模型解析。
    if (response.status === 304 || (response.config.responseType === 'blob' && response.data instanceof Blob)) return response
    const result: ApiResult<unknown> = response.data
    if (result?.succeed !== true) {
      throw new axios.AxiosError('The API request failed.', 'ERR_BAD_RESPONSE', response.config, response.request, response)
    }
    response.data = result.data
    return response
  })
}

const refreshKey = 'draw-pivot.refresh'
let accessToken: string | undefined
let refreshing: Promise<void> | undefined
let sessionVersion = 0

/** 服务端返回的访问凭据和一次性刷新凭据。 */
interface Tokens {
  access_token: string
  refresh_token: string
}

/** 当前会话可公开展示的用户资料与个人资料申请状态。 */
export interface Profile extends User {
  resources: Resource[]
  latest_profile_request: ProfileChangeRequest | null
}

/** 记录业务请求所属的登录会话，防止切换账号后重放旧请求。 */
interface AuthRetry {
  sessionVersion?: number
  retried?: boolean
}

/** 访问令牌只放在内存，刷新令牌保留在当前标签页以支持页面重载。 */
function saveTokens(tokens: Tokens) {
  sessionStorage.setItem(refreshKey, tokens.refresh_token)
  accessToken = tokens.access_token
}

/** 清除本地凭据，使此前正在处理的刷新结果作废。 */
function clearTokens() {
  clearPreviewCache()
  clearAvatarCache()
  sessionVersion += 1
  accessToken = undefined
  refreshing = undefined
  sessionStorage.removeItem(refreshKey)
}

/** 登录请求仅提交用户名和密码，令牌不进入 Pinia 状态。 */
export async function signIn(username: string, password: string): Promise<Profile> {
  const { data } = await authApi.post<Tokens & { user: Profile }>('/auth/login', { username, password })
  clearTokens()
  saveTokens(data)
  return data.user
}

/** 改密成功后服务端已撤销全部会话，同步清除本地令牌。 */
export async function changePassword(currentPassword: string, newPassword: string) {
  await api.put('/auth/password', { current_password: currentPassword, new_password: newPassword })
  clearTokens()
}

/** 提交本人姓名和手机号修改，普通用户进入审核，管理员直接生效。 */
export async function updateMyProfile(displayName: string | null, phone: string | null): Promise<SelfProfileResult> {
  return (await api.put<SelfProfileResult>('/auth/me/profile', {
    display_name: displayName,
    phone,
  })).data
}

/** 撤回当前账号尚未审核的个人资料修改申请。 */
export async function withdrawMyProfileRequest() {
  await api.delete('/auth/me/profile-request')
}

/** 使用最新的刷新凭据撤销会话，即使访问令牌已过期也能退出。 */
export async function signOut() {
  if (refreshing) await refreshing
  const token = sessionStorage.getItem(refreshKey) ?? accessToken
  if (token) {
    await authApi.post('/auth/logout', null, { headers: { Authorization: `Bearer ${token}` } })
  }
  clearTokens()
}

/** 为受保护的同源请求添加凭据，同一页面的并发请求共享一次刷新。 */
export function installSessionRefresh(onExpired: () => void) {
  /** 只在服务端拒绝本次登录的凭据时退出，网络错误允许稍后重试。 */
  function expire() {
    clearTokens()
    onExpired()
  }

  /** 轮换凭据，忽略退出或重新登录之前发出的刷新请求。 */
  function refresh() {
    if (refreshing) return refreshing
    const token = sessionStorage.getItem(refreshKey)
    if (!token) {
      expire()
      throw new Error('No refresh token is available.')
    }
    const version = sessionVersion
    refreshing = authApi.post<Tokens>('/auth/refresh', null, {
      headers: { Authorization: `Bearer ${token}` },
    }).then(({ data }) => {
      if (version !== sessionVersion) throw new Error('The login session has changed.')
      saveTokens(data)
    }).catch((error: unknown) => {
      if (version === sessionVersion && axios.isAxiosError(error) && error.response?.status === 401) {
        expire()
      }
      throw error
    }).finally(() => {
      if (version === sessionVersion) refreshing = undefined
    })
    return refreshing
  }

  api.interceptors.request.use(async (config) => {
    // 限制业务客户端的目标地址，防止令牌被带到其他站点。
    const target = new URL(api.getUri(config), window.location.origin)
    if (target.origin !== window.location.origin || !target.pathname.startsWith('/api/v1/')) {
      throw new Error('The request is outside the application API.')
    }
    const request: typeof config & AuthRetry = config
    request.sessionVersion ??= sessionVersion
    if (request.sessionVersion !== sessionVersion) throw new Error('The login session has changed.')
    // 页面重载后先恢复内存中的访问令牌，再发送业务请求。
    if (!accessToken) await refresh()
    config.headers.set('Authorization', `Bearer ${accessToken}`)
    return config
  })

  api.interceptors.response.use(undefined, async (error: unknown) => {
    if (!axios.isAxiosError(error) || !error.config || error.response?.status !== 401) {
      throw error
    }
    const config: typeof error.config & AuthRetry = error.config
    if (config.sessionVersion !== sessionVersion) throw error
    if (config.retried) {
      expire()
      throw error
    }
    config.retried = true
    // 延迟返回的旧令牌错误可直接使用已轮换的访问令牌，每个请求最多重试一次。
    if (config.headers.get('Authorization') === `Bearer ${accessToken}`) await refresh()
    return api.request(config)
  })
}

/** 从统一错误响应提取业务码，供调用方识别版本冲突等可处理的失败。 */
export function errorCode(error: unknown): string | undefined {
  return axios.isAxiosError(error) ? error.response?.data?.data?.code : undefined
}

/** 优先显示接口返回的用户提示，网络异常时提供统一的中文提示。 */
export function errorMessage(error: unknown): string {
  const message = axios.isAxiosError(error) && error.response?.data?.message
  return typeof message === 'string' ? message : '无法连接服务，请稍后重试'
}
