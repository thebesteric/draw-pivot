/** 用户展示名、首字徽章和手机号校验与脱敏工具。 */

export const CN_PHONE_PATTERN = /^1[3-9]\d{9}$/

/** 优先显示用户真实姓名，未填写时回退为登录用户名。 */
export function displayLabel(user?: { display_name?: string | null; username?: string | null } | null): string {
  const name = user?.display_name?.trim()
  return name || user?.username || ''
}

/** 头像缺失时提取姓名或用户名的首个可见字符作为暖色徽章。 */
export function avatarInitial(name?: string | null, username?: string | null): string {
  const text = name?.trim() || username?.trim() || '?'
  return [...text][0]?.toUpperCase() || '?'
}

/** 校验非空手机号是否符合中国大陆 11 位格式，空值视为合法。 */
export function validateCnPhone(phone: string): string | null {
  const trimmed = phone.trim()
  if (!trimmed) return null
  return CN_PHONE_PATTERN.test(trimmed) ? null : '请输入有效的 11 位中国大陆手机号'
}

/** 格式化后台展示的手机号，支持按开关切换中间四位脱敏。 */
export function formatPhone(phone: string | null | undefined, masked: boolean): string {
  if (!phone) return '—'
  if (masked && CN_PHONE_PATTERN.test(phone)) {
    return phone.slice(0, 3) + '****' + phone.slice(7)
  }
  return phone
}
