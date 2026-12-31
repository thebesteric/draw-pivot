import { randomUUID } from 'node:crypto'
import { expect, test, type Page } from '@playwright/test'

const { TEST_URL, TEST_ROOT_PASSWORD } = process.env
test.use({ baseURL: TEST_URL, locale: 'zh-CN' })
test.skip(!TEST_ROOT_PASSWORD || !TEST_URL, '仅在已配置独立测试环境的管理员密码时运行')

/** 使用指定测试账号登录，确认已进入项目列表。 */
async function login(page: Page, username: string, password: string) {
  await page.goto('/login')
  await page.locator('#username').fill(username)
  await page.locator('#password').fill(password)
  await page.getByRole('button', { name: '登录', exact: true }).click()
  await expect(page.getByRole('heading', { name: '我的项目' })).toBeVisible()
}

/** 从头像菜单切换到管理后台。 */
async function adminMode(page: Page) {
  await page.getByRole('button', { name: '账号菜单' }).click()
  await page.getByRole('link', { name: 'Admin 管理后台' }).click()
  await expect(page.getByRole('heading', { name: '管理后台' })).toBeVisible()
}

/** 使用菜单退出，等待旧会话清理完成。 */
async function logout(page: Page) {
  await page.getByRole('button', { name: '账号菜单' }).click()
  await page.getByRole('button', { name: '退出登录' }).click()
  await expect(page).toHaveURL(/\/login$/)
}

/** 在管理后台创建独立测试账号，支持填写可选姓名和手机号。 */
async function create(
  page: Page,
  account: string,
  password: string,
  extra?: { displayName?: string; phone?: string },
) {
  const dialog = page.getByRole('dialog')
  await page.getByRole('button', { name: '创建用户', exact: true }).click()
  await dialog.locator('#account').fill(account)
  await dialog.locator('#initial-password').fill(password)
  if (extra?.displayName) await dialog.locator('#display-name').fill(extra.displayName)
  if (extra?.phone) await dialog.locator('#phone').fill(extra.phone)
  await dialog.getByRole('button', { name: '创建用户' }).click()
  await expect(page.locator('tbody tr').filter({ hasText: account })).toBeVisible()
}

test('root 提升管理员，管理员在表格后台创建账号、审核资料、授权及重置密码', async ({ page }) => {
  test.setTimeout(90000)
  const id = randomUUID().slice(0, 8)
  const manager = 'manager-' + id
  const staff = 'staff-' + id
  const role = '报表查看-' + id
  const resource = '报表-' + id
  const password = randomUUID()
  const dialog = page.getByRole('dialog')
  const save = dialog.getByRole('button', { name: '保存权限' })

  await login(page, 'root', TEST_ROOT_PASSWORD!)
  await expect(page.getByRole('link', { name: '用户管理' })).toHaveCount(0)
  await adminMode(page)
  await create(page, manager, password, { displayName: '项目主管', phone: '13812345678' })
  const row = page.locator('tbody tr').filter({ hasText: manager })
  await expect(row).toContainText('项目主管')
  await expect(row).toContainText('138****5678')
  await page.getByLabel('手机号脱敏显示').uncheck()
  await expect(row).toContainText('13812345678')
  await row.getByRole('button', { name: '设为管理员' }).click()
  await dialog.getByRole('button', { name: '设为管理员' }).click()
  await expect(row.getByRole('button', { name: '撤销管理员' })).toBeVisible()
  await logout(page)

  await login(page, manager, password)
  await adminMode(page)
  await create(page, staff, password)
  await expect(page.getByRole('button', { name: '设为管理员' })).toHaveCount(0)
  await expect(page.locator('tbody tr').filter({ hasText: '@root' }).getByRole('button', { name: '编辑资料' })).toHaveCount(0)

  await page.getByRole('link', { name: '资源管理' }).click()
  await page.getByRole('button', { name: '登记资源' }).click()
  await dialog.getByLabel('资源名称').fill(resource)
  await dialog.getByLabel('菜单路径').fill('/reports/' + id)
  await dialog.getByRole('button', { name: '登记资源' }).click()
  await expect(page.locator('tbody tr').filter({ hasText: resource })).toBeVisible()

  await page.getByRole('link', { name: '角色管理' }).click()
  await page.getByRole('button', { name: '新建角色' }).click()
  await dialog.getByLabel('角色名称').fill(role)
  await dialog.getByRole('checkbox', { name: resource }).check()
  await save.click()
  await expect(page.locator('tbody tr').filter({ hasText: role })).toBeVisible()

  await page.setViewportSize({ width: 375, height: 812 })
  await page.getByRole('link', { name: '用户管理' }).click()
  await page.getByLabel('搜索用户').fill(staff)
  const entry = page.locator('tbody tr').filter({ hasText: staff })
  await entry.getByRole('button', { name: '授权' }).click()
  await dialog.getByRole('checkbox', { name: role }).check()
  await expect(dialog.getByText('角色已授予')).toBeVisible()
  await dialog.getByRole('checkbox', { name: resource }).check()
  await save.click()
  await expect(dialog).toHaveCount(0)
  await entry.getByRole('button', { name: '重置密码' }).click()
  const nextPassword = randomUUID()
  await dialog.getByLabel('新密码', { exact: true }).fill(nextPassword)
  await dialog.getByLabel('确认新密码').fill(nextPassword)
  await dialog.getByRole('button', { name: '重置密码' }).click()
  await expect(dialog).toHaveCount(0)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)

  await page.setViewportSize({ width: 1280, height: 800 })
  await page.getByRole('link', { name: '返回工作台' }).click()
  await logout(page)

  // 普通用户修改姓名和手机号需提交管理员审核
  await login(page, staff, nextPassword)
  await page.getByRole('button', { name: '账号菜单' }).click()
  await expect(page.getByRole('link', { name: 'Admin 管理后台' })).toHaveCount(0)
  await page.getByRole('button', { name: '个人资料' }).click()
  await dialog.locator('#self-display-name').fill('深化设计小周')
  await dialog.locator('#self-phone').fill('13987654321')
  await dialog.getByRole('button', { name: '提交审核' }).click()
  await expect(dialog.getByText('资料修改审核中')).toBeVisible()
  await dialog.getByRole('button', { name: '关闭' }).click()

  await page.goto('/admin/roles')
  await expect(page).toHaveURL(/\/projects$/)
  await page.getByRole('button', { name: '账号菜单' }).click()
  await page.getByRole('button', { name: '修改密码' }).click()
  const changedPassword = randomUUID()
  await dialog.getByLabel('当前密码').fill(nextPassword)
  await dialog.getByLabel('新密码', { exact: true }).fill(changedPassword)
  await dialog.getByLabel('确认新密码').fill(changedPassword)
  await dialog.getByRole('button', { name: '确认修改' }).click()
  await expect(page).toHaveURL(/\/login$/)

  // 管理员在用户管理中筛选待审资料，点击用户打开历史变更抽屉并审核通过
  await login(page, manager, password)
  await adminMode(page)
  await page.getByRole('button', { name: /待审资料/ }).click()
  const pendingRow = page.locator('tbody tr').filter({ hasText: staff })
  await expect(pendingRow).toBeVisible()
  await pendingRow.getByRole('button', { name: new RegExp(staff) }).click()
  const drawer = page.getByRole('dialog', { name: '用户资料与变更历史' })
  await expect(drawer).toContainText('深化设计小周')
  await drawer.getByRole('button', { name: '通过审核' }).click()
  await expect(drawer.getByText('审核通过')).toBeVisible()
  await drawer.getByRole('button', { name: '关闭此对话框' }).click()
  await logout(page)

  await login(page, staff, changedPassword)
  await expect(page.getByRole('button', { name: '账号菜单' })).toContainText('深化设计小周')
})
