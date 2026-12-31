import { ref } from 'vue'
import { defineStore } from 'pinia'
import { api, signIn, signOut, type Profile } from '../api'

/** 集中维护登录状态，供页面和路由守卫共享。 */
export const useAuth = defineStore('auth', () => {
  const user = ref<Profile | null>(null)

  /** 通过访问令牌取得服务端确认的用户身份。 */
  async function restore() {
    user.value = (await api.get<Profile>('/auth/me')).data
  }

  /** 登录成功后只将用户资料放入响应式状态。 */
  async function login(username: string, password: string) {
    user.value = await signIn(username, password)
  }

  /** 服务端撤销会话后同步清除本地用户资料。 */
  async function logout() {
    await signOut()
    user.value = null
  }

  /** 仅控制界面可见性，服务端对每次管理请求独立鉴权。 */
  function can(type: string, value: string) {
    return user.value?.resources.some(item => item.resource_type === type && item.resource_value === value) ?? false
  }

  return { user, restore, login, logout, can }
})
