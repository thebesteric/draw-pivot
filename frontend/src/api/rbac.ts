import { api } from './index'
import type { Grants, Resource, Role, User } from '../types/rbac'

/** 进入管理员专用页面后读取用户、角色和资源目录。 */
export async function loadDirectory(signal: AbortSignal) {
  const [users, roles, resources] = await Promise.all([
    api.get<User[]>('/users', { signal }),
    api.get<Role[]>('/roles', { signal }),
    api.get<Resource[]>('/resources', { signal }),
  ])
  return { users: users.data ?? [], roles: roles.data ?? [], resources: resources.data ?? [] }
}

/** 仅 root 可变更其他用户的管理身份。 */
export async function setAdmin(id: string, isAdmin: boolean) {
  await api.put(`/users/${id}/admin`, { is_admin: isAdmin })
}

/** 重置其他账号的密码并撤销目标账号会话。 */
export async function resetPassword(id: string, password: string) {
  await api.put(`/users/${id}/password`, { new_password: password })
}

/** 登记可分配的业务菜单或按钮，管理身份不受资源授权影响。 */
export async function createResource(resource: Omit<Resource, 'id'>) {
  await api.post('/resources', resource)
}

/** 创建普通账号，授权通过单独的受保护操作完成。 */
export async function createUser(username: string, password: string) {
  await api.post('/users', { username, password })
}

/** 读取角色与直接授权，避免把继承资源复制为永久的直授。 */
export async function userGrants(id: string, signal: AbortSignal) {
  return (await api.get<Grants>(`/users/${id}/grants`, { signal })).data
}

/** 一次提交用户的完整角色集合和直接资源集合。 */
export async function saveGrants(id: string, grants: Grants) {
  await api.put(`/users/${id}/grants`, grants)
}

/** 新建角色时可指定名称和说明，已有角色仅更新资源集合。 */
export async function saveRole(id: string | undefined, name: string, description: string, resourceIds: string[]) {
  const grants = { resource_ids: resourceIds }
  if (id) await api.put(`/roles/${id}/resources`, grants)
  else await api.post('/roles', { ...grants, role_name: name, role_desc: description || null })
}
