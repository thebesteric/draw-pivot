/** 用户公开账号资料及头像标识。 */
export interface User {
  id: string
  username: string
  display_name: string | null
  phone: string | null
  avatar_key: string | null
  is_admin: boolean
  is_active: boolean
}

/** 管理后台用户表格行数据，附带业务角色与待审资料标记。 */
export interface UserSummary extends User {
  role_ids: string[]
  role_names: string[]
  has_pending_request: boolean
}

/** 用户姓名与手机号历史变更及审核申请记录。 */
export interface ProfileChangeRequest {
  id: string
  user_id: string
  username: string
  change_source: 'self_request' | 'admin_edit'
  previous_display_name: string | null
  previous_phone: string | null
  current_display_name: string | null
  current_phone: string | null
  avatar_key: string | null
  requested_display_name: string | null
  requested_phone: string | null
  status: 'pending' | 'approved' | 'rejected' | 'cancelled'
  review_note: string | null
  created_at: string
  reviewed_at: string | null
  reviewed_by_name: string | null
}

/** 个人资料修改提交结果，区分管理员直接生效与普通用户待审核。 */
export interface SelfProfileResult {
  applied: boolean
  profile: User
  request: ProfileChangeRequest | null
}

/** 资源类型使用开放字符串，界面可以显示新增类型。 */
export interface Resource {
  id: string
  resource_name: string
  resource_type: string
  resource_value: string
  description: string | null
}

/** 业务角色、显式包含的资源及已关联账号数。 */
export interface Role {
  id: string
  role_name: string
  role_desc: string | null
  resource_ids: string[]
  user_count: number
}

/** 账号持有的角色和直接资源，分别维护两个集合。 */
export interface Grants {
  role_ids: string[]
  resource_ids: string[]
}
