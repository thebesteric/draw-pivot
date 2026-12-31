/** 用户列表中的公开账号信息。 */
export interface User {
  id: string
  username: string
  is_admin: boolean
}

/** 资源类型使用开放字符串，界面可以显示新增类型。 */
export interface Resource {
  id: string
  resource_name: string
  resource_type: string
  resource_value: string
  description: string | null
}

/** 业务角色与其显式包含的资源。 */
export interface Role {
  id: string
  role_name: string
  role_desc: string | null
  resource_ids: string[]
}

/** 账号持有的角色和直接资源，分别维护两个集合。 */
export interface Grants {
  role_ids: string[]
  resource_ids: string[]
}
