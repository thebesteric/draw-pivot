import { api } from './index'
import type { Grants, ProfileChangeRequest, Resource, Role, User, UserSummary } from '../types/rbac'

/** 进入管理员专用页面后并行读取用户、角色和资源目录。 */
export async function loadDirectory(signal: AbortSignal) {
  const [users, roles, resources] = await Promise.all([
    api.get<UserSummary[]>('/users', { signal }),
    api.get<Role[]>('/roles', { signal }),
    api.get<Resource[]>('/resources', { signal }),
  ])
  return {
    users: users.data ?? [],
    roles: roles.data ?? [],
    resources: resources.data ?? [],
  }
}

/** 按用户维度读取姓名与手机号的历史变更及待审申请。 */
export async function userProfileHistory(userId: string, signal?: AbortSignal): Promise<ProfileChangeRequest[]> {
  return (await api.get<ProfileChangeRequest[]>(`/users/${userId}/profile-history`, { signal })).data ?? []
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

/** 创建普通账号，可同时填写可选的用户姓名与手机号。 */
export async function createUser(payload: {
  username: string
  password: string
  display_name?: string | null
  phone?: string | null
}): Promise<User> {
  return (await api.post<User>('/users', payload)).data
}

/** 管理员直接修改目标用户的姓名和手机号。 */
export async function updateUserProfile(
  id: string,
  displayName: string | null,
  phone: string | null,
): Promise<User> {
  return (await api.put<User>(`/users/${id}/profile`, {
    display_name: displayName,
    phone,
  })).data
}

/** 管理员审核通过或驳回用户的姓名与手机号修改申请。 */
export async function reviewProfileRequest(
  id: string,
  approved: boolean,
  reviewNote?: string | null,
): Promise<ProfileChangeRequest> {
  return (await api.put<ProfileChangeRequest>(`/profile-requests/${id}/review`, {
    approved,
    review_note: reviewNote || null,
  })).data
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
