<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElButton, ElIcon, ElInput, ElMessage, ElTable, ElTableColumn, ElTooltip } from 'element-plus'
import {
  Plus,
  User as UserIcon,
  Key,
  Grid,
  Collection,
  Search,
  EditPen,
  Lock,
  Clock,
  Medal,
  CircleClose,
  CopyDocument,
} from '@element-plus/icons-vue'
import { loadDirectory } from '../api/rbac'
import AccessDialog from '../components/AccessDialog.vue'
import AccountDialog from '../components/AccountDialog.vue'
import FontLibrary from '../components/FontLibrary.vue'
import ResourceDialog from '../components/ResourceDialog.vue'
import UserAvatar from '../components/UserAvatar.vue'
import UserHistoryDrawer from '../components/UserHistoryDrawer.vue'
import { useQuery } from '../composables/useQuery'
import { useAuth } from '../stores/auth'
import type { Role, UserSummary } from '../types/rbac'
import { displayLabel, formatPhone } from '../utils/user'

const auth = useAuth()
const route = useRoute()
const root = computed(() => auth.user?.username === 'root')
const sections = [
  { key: 'users', label: '用户管理', path: '/admin', icon: UserIcon },
  { key: 'roles', label: '角色管理', path: '/admin/roles', icon: Key },
  { key: 'resources', label: '资源管理', path: '/admin/resources', icon: Grid },
  { key: 'fonts', label: '字体库', path: '/admin/fonts', icon: Collection },
] as const
const tab = computed(() => String(route.params.section || 'users'))

const account = ref<InstanceType<typeof AccountDialog>['$props']['action']>()
const access = ref<InstanceType<typeof AccessDialog>['$props']['action']>()
const resource = ref(false)
const inspectedUserId = ref<string | null>(null)
const { data, loading, error, reload } = useQuery(async signal => (tab.value === 'fonts' ? null : loadDirectory(signal)))

// 各模块模糊搜索与筛选条件
const userQuery = ref('')
const userFilter = ref<'all' | 'pending' | 'admin' | 'normal'>('all')
const maskPhone = ref(true)
const roleQuery = ref('')
const resourceQuery = ref('')
const resourceTypeFilter = ref<'all' | 'menu' | 'button'>('all')

const pendingUsersCount = computed(
  () => data.value?.users.filter(item => item.has_pending_request).length ?? 0,
)

const inspectedUser = computed(
  () => (inspectedUserId.value ? data.value?.users.find(u => u.id === inspectedUserId.value) ?? null : null),
)

const filteredUsers = computed(() => {
  const list = data.value?.users ?? []
  const q = userQuery.value.trim().toLowerCase()
  return list.filter((item) => {
    if (userFilter.value === 'pending' && !item.has_pending_request) return false
    if (userFilter.value === 'admin' && !item.is_admin) return false
    if (userFilter.value === 'normal' && item.is_admin) return false
    if (!q) return true
    return [item.username, item.display_name ?? '', item.phone ?? '', ...item.role_names]
      .join(' ')
      .toLowerCase()
      .includes(q)
  })
})

const resourceNameMap = computed(() => new Map((data.value?.resources ?? []).map(r => [r.id, r.resource_name])))

const filteredRoles = computed(() => {
  const list = data.value?.roles ?? []
  const q = roleQuery.value.trim().toLowerCase()
  return list.filter((role) => {
    if (!q) return true
    const names = role.resource_ids.map(id => resourceNameMap.value.get(id) ?? '')
    return [role.role_name, role.role_desc ?? '', ...names].join(' ').toLowerCase().includes(q)
  })
})

const filteredResources = computed(() => {
  const list = data.value?.resources ?? []
  const q = resourceQuery.value.trim().toLowerCase()
  return list.filter((item) => {
    if (resourceTypeFilter.value !== 'all' && item.resource_type !== resourceTypeFilter.value) return false
    if (!q) return true
    return [item.resource_name, item.resource_value, item.description ?? ''].join(' ').toLowerCase().includes(q)
  })
})

/** 按后台管理层级判断是否允许当前管理员操作指定用户。 */
function canManage(user: UserSummary) {
  return user.id !== auth.user?.id && user.username !== 'root' && (root.value || !user.is_admin)
}

/** 点击资源权限标识复制到剪贴板。 */
async function copyIdentifier(value: string) {
  try {
    await navigator.clipboard.writeText(value)
    ElMessage.success('已复制标识：' + value)
  } catch {
    ElMessage.info(value)
  }
}

/** 关闭编辑弹窗后重新加载目录，避免保留旧的管理员身份和角色快照。 */
function saved() {
  account.value = undefined
  access.value = undefined
  resource.value = false
  reload()
}
</script>

<template>
  <div class="page-heading">
    <div>
      <h1>管理后台</h1>
      <div class="subtitle">
        {{ root ? '超级管理员' : '管理员' }} · {{ displayLabel(auth.user) }}
        <template v-if="auth.user?.display_name"> (@{{ auth.user.username }})</template>
      </div>
    </div>
    <ElButton v-if="tab === 'users'" type="primary" :icon="Plus" :disabled="!data"
      @click="account = { kind: 'create' }">创建用户</ElButton>
    <ElButton v-else-if="tab === 'roles'" type="primary" :icon="Plus" :disabled="!data"
      @click="access = { kind: 'role' }">新建角色</ElButton>
    <ElButton v-else-if="tab === 'resources'" type="primary" :icon="Plus" :disabled="!data"
      @click="resource = true">登记资源</ElButton>
  </div>

  <section class="surface collection" :aria-busy="loading" aria-label="管理后台">
    <nav class="admin-nav" aria-label="管理导航">
      <RouterLink v-for="item in sections" :key="item.key" :to="item.path"
        :aria-current="tab === item.key ? 'page' : undefined">
        <ElIcon><component :is="item.icon" /></ElIcon>
        <span>{{ item.label }}</span>
        <span v-if="item.key === 'users' && pendingUsersCount > 0" class="nav-badge" title="存在待审核资料申请">
          {{ pendingUsersCount }}
        </span>
      </RouterLink>
    </nav>

    <FontLibrary v-if="tab === 'fonts'" />
    <div v-else-if="loading" class="state-box">正在加载…</div>
    <div v-else-if="error" class="state-box" role="alert">
      {{ error }} <ElButton @click="reload">重试</ElButton>
    </div>

    <template v-else-if="data">
      <!-- 用户管理表格 -->
      <div v-if="tab === 'users'" class="tab-pane">
        <div class="table-toolbar">
          <div class="toolbar-left">
            <ElInput v-model="userQuery" class="search-box" clearable placeholder="模糊搜索用户名、姓名、手机号或角色"
              :prefix-icon="Search" aria-label="搜索用户" />
            <div class="chip-group" role="group" aria-label="用户筛选">
              <button type="button" class="chip" :aria-pressed="userFilter === 'all'"
                @click="userFilter = 'all'">全部 ({{ data.users.length }})</button>
              <button type="button" class="chip warn" :aria-pressed="userFilter === 'pending'"
                @click="userFilter = 'pending'">待审资料 ({{ pendingUsersCount }})</button>
              <button type="button" class="chip" :aria-pressed="userFilter === 'admin'"
                @click="userFilter = 'admin'">管理员 ({{ data.users.filter(u => u.is_admin).length }})</button>
              <button type="button" class="chip" :aria-pressed="userFilter === 'normal'"
                @click="userFilter = 'normal'">普通用户 ({{ data.users.filter(u => !u.is_admin).length }})</button>
            </div>
          </div>
          <label class="mask-toggle">
            <input v-model="maskPhone" type="checkbox" />
            手机号脱敏显示
          </label>
        </div>

        <ElTable :data="filteredUsers" class="dp-table" row-key="id" empty-text="未找到匹配的用户">
          <ElTableColumn label="用户" min-width="220">
            <template #default="{ row }">
              <button type="button" class="user-trigger" title="点击查看历史资料变更与审核"
                @click="inspectedUserId = row.id">
                <UserAvatar :user-id="row.id" :avatar-key="row.avatar_key" :name="row.display_name"
                  :username="row.username" :size="36" />
                <div class="user-meta">
                  <div class="user-title-row">
                    <strong>{{ displayLabel(row) }}</strong>
                    <span v-if="row.has_pending_request" class="pending-pill">待审资料</span>
                  </div>
                  <span class="sub-line">@{{ row.username }}</span>
                </div>
              </button>
            </template>
          </ElTableColumn>
          <ElTableColumn label="手机号" width="142">
            <template #default="{ row }">
              <span class="tabular">{{ formatPhone(row.phone, maskPhone) }}</span>
            </template>
          </ElTableColumn>
          <ElTableColumn label="管理身份" width="112">
            <template #default="{ row }">
              <span :class="['tag', row.is_admin ? 'accent' : 'neutral']">
                {{ !row.is_admin ? '普通用户' : row.username === 'root' ? '超级管理员' : '管理员' }}
              </span>
            </template>
          </ElTableColumn>
          <ElTableColumn label="业务角色" min-width="165">
            <template #default="{ row }">
              <div v-if="row.role_names.length" class="tag-list">
                <span v-for="name in row.role_names.slice(0, 2)" :key="name" class="tag outline">{{ name }}</span>
                <span v-if="row.role_names.length > 2" class="tag accent">+{{ row.role_names.length - 2 }}</span>
              </div>
              <span v-else class="muted-text">未分配角色</span>
            </template>
          </ElTableColumn>
          <ElTableColumn label="状态" width="84">
            <template #default="{ row }">
              <span :class="['status-dot', row.is_active ? 'ok' : 'off']">
                {{ row.is_active ? '正常' : '已停用' }}
              </span>
            </template>
          </ElTableColumn>
          <ElTableColumn label="操作" width="200" align="right">
            <template #default="{ row }">
              <div class="icon-ops">
                <ElTooltip content="资料变更记录" placement="top">
                  <button type="button" :class="['icon-btn', { alert: row.has_pending_request }]"
                    aria-label="资料变更记录" @click="inspectedUserId = row.id">
                    <ElIcon><Clock /></ElIcon>
                  </button>
                </ElTooltip>
                <span v-if="row.id === auth.user?.id" class="self-tag">当前账号</span>
                <!-- 后台不操作本人或 root，其他管理员仅允许 root 管理。 -->
                <template v-else-if="canManage(row as UserSummary)">
                  <ElTooltip content="编辑资料" placement="top">
                    <button type="button" class="icon-btn" aria-label="编辑资料"
                      @click="account = { kind: 'profile', user: row as UserSummary }">
                      <ElIcon><EditPen /></ElIcon>
                    </button>
                  </ElTooltip>
                  <ElTooltip content="授权" placement="top">
                    <button type="button" class="icon-btn" aria-label="授权"
                      @click="access = { kind: 'grants', user: row as UserSummary }">
                      <ElIcon><Key /></ElIcon>
                    </button>
                  </ElTooltip>
                  <ElTooltip content="重置密码" placement="top">
                    <button type="button" class="icon-btn" aria-label="重置密码"
                      @click="account = { kind: 'reset', user: row as UserSummary }">
                      <ElIcon><Lock /></ElIcon>
                    </button>
                  </ElTooltip>
                  <ElTooltip v-if="root" :content="row.is_admin ? '撤销管理员' : '设为管理员'" placement="top">
                    <button type="button" :class="['icon-btn', { danger: row.is_admin }]"
                      :aria-label="row.is_admin ? '撤销管理员' : '设为管理员'"
                      @click="account = { kind: 'admin', user: row as UserSummary }">
                      <ElIcon><component :is="row.is_admin ? CircleClose : Medal" /></ElIcon>
                    </button>
                  </ElTooltip>
                </template>
              </div>
            </template>
          </ElTableColumn>
        </ElTable>

        <div class="table-foot tabular">
          <span>显示 {{ filteredUsers.length }} / {{ data.users.length }} 位用户</span>
          <span>点击用户可查看其历史资料变更并完成待审资料审核</span>
        </div>
      </div>

      <!-- 角色管理表格 -->
      <div v-else-if="tab === 'roles'" class="tab-pane">
        <div class="table-toolbar">
          <div class="toolbar-left">
            <ElInput v-model="roleQuery" class="search-box" clearable placeholder="模糊搜索角色名称、说明或包含的资源"
              :prefix-icon="Search" aria-label="搜索角色" />
          </div>
          <span class="muted-text tabular">共 {{ filteredRoles.length }} 个角色</span>
        </div>
        <ElTable :data="filteredRoles" class="dp-table" row-key="id"
          :empty-text="roleQuery ? '未找到匹配的角色' : '暂无业务角色。可先登记资源，再新建角色分配权限。'">
          <ElTableColumn prop="role_name" label="角色名称" min-width="150">
            <template #default="{ row }">
              <strong>{{ row.role_name }}</strong>
            </template>
          </ElTableColumn>
          <ElTableColumn label="角色说明" min-width="200">
            <template #default="{ row }">
              <span class="muted-text">{{ row.role_desc || '—' }}</span>
            </template>
          </ElTableColumn>
          <ElTableColumn label="已授资源" min-width="260">
            <template #default="{ row }">
              <div v-if="row.resource_ids.length" class="tag-list">
                <span v-for="id in row.resource_ids.slice(0, 4)" :key="id" class="tag outline">
                  {{ resourceNameMap.get(id) ?? id }}
                </span>
                <span v-if="row.resource_ids.length > 4" class="tag accent">+{{ row.resource_ids.length - 4 }}</span>
              </div>
              <span v-else class="muted-text">暂无资源</span>
            </template>
          </ElTableColumn>
          <ElTableColumn label="关联成员" width="100">
            <template #default="{ row }">
              <span class="tabular">{{ row.user_count }} 人</span>
            </template>
          </ElTableColumn>
          <ElTableColumn label="操作" width="84" align="right">
            <template #default="{ row }">
              <div class="icon-ops">
                <ElTooltip content="编辑权限" placement="top">
                  <button type="button" class="icon-btn" aria-label="编辑权限"
                    @click="access = { kind: 'role', role: row as Role }">
                    <ElIcon><EditPen /></ElIcon>
                  </button>
                </ElTooltip>
              </div>
            </template>
          </ElTableColumn>
        </ElTable>
      </div>

      <!-- 资源管理表格 -->
      <div v-else class="tab-pane">
        <div class="table-toolbar">
          <div class="toolbar-left">
            <ElInput v-model="resourceQuery" class="search-box" clearable placeholder="模糊搜索资源名称、标识或说明"
              :prefix-icon="Search" aria-label="搜索资源" />
            <div class="chip-group" role="group" aria-label="资源类型筛选">
              <button type="button" class="chip" :aria-pressed="resourceTypeFilter === 'all'"
                @click="resourceTypeFilter = 'all'">全部 ({{ data.resources.length }})</button>
              <button type="button" class="chip" :aria-pressed="resourceTypeFilter === 'menu'"
                @click="resourceTypeFilter = 'menu'">菜单</button>
              <button type="button" class="chip" :aria-pressed="resourceTypeFilter === 'button'"
                @click="resourceTypeFilter = 'button'">按钮</button>
            </div>
          </div>
          <span class="muted-text tabular">共 {{ filteredResources.length }} 项资源</span>
        </div>
        <ElTable :data="filteredResources" class="dp-table" row-key="id"
          :empty-text="resourceQuery ? '未找到匹配的资源' : '暂无资源。点击「登记资源」添加业务菜单或按钮。'">
          <ElTableColumn label="类型" width="90">
            <template #default="{ row }">
              <span :class="['tag', row.resource_type === 'menu' ? 'accent' : 'neutral']">
                {{ row.resource_type === 'menu' ? '菜单' : row.resource_type === 'button' ? '按钮' : row.resource_type }}
              </span>
            </template>
          </ElTableColumn>
          <ElTableColumn prop="resource_name" label="资源名称" min-width="150">
            <template #default="{ row }">
              <strong>{{ row.resource_name }}</strong>
            </template>
          </ElTableColumn>
          <ElTableColumn label="权限标识 / 路径" min-width="210">
            <template #default="{ row }">
              <ElTooltip content="点击复制标识" placement="top">
                <button type="button" class="code-pill" @click="copyIdentifier(row.resource_value)">
                  <code>{{ row.resource_value }}</code>
                  <ElIcon class="copy-icon"><CopyDocument /></ElIcon>
                </button>
              </ElTooltip>
            </template>
          </ElTableColumn>
          <ElTableColumn label="说明" min-width="220">
            <template #default="{ row }">
              <span class="muted-text">{{ row.description || '—' }}</span>
            </template>
          </ElTableColumn>
        </ElTable>
      </div>

      <AccessDialog v-if="access" :action="access" :roles="data.roles" :resources="data.resources"
        @close="access = undefined" @saved="saved" />
      <AccountDialog v-if="account" :action="account" @close="account = undefined" @saved="saved" />
      <ResourceDialog v-if="resource" @close="resource = false" @saved="saved" />
      <UserHistoryDrawer v-if="inspectedUser" :user="inspectedUser" :can-manage="canManage(inspectedUser)"
        :mask-phone="maskPhone" @close="inspectedUserId = null" @updated="reload"
        @edit-profile="u => { account = { kind: 'profile', user: u } }" />
    </template>
  </section>
</template>

<style scoped>
.subtitle { overflow-wrap: anywhere; display: block; }
.admin-nav {
  display: flex; gap: 28px; padding: 0 26px; border-bottom: 1px solid var(--line);
  overflow-x: auto; white-space: nowrap;
}
.admin-nav a {
  display: inline-flex; align-items: center; gap: 7px; padding: 17px 0;
  color: var(--muted); border-bottom: 2px solid transparent; flex: none;
}
.admin-nav a[aria-current=page] { color: var(--accent); border-color: currentColor; font-weight: 600; }
.nav-badge {
  display: inline-flex; align-items: center; justify-content: center;
  min-width: 18px; height: 18px; padding: 0 6px; border-radius: 99px;
  background: var(--amber-tint); color: var(--amber); font-size: 11px; font-weight: 600;
  font-variant-numeric: tabular-nums;
}
.state-box { padding: 48px 26px; text-align: center; color: var(--muted); font-size: 14px; }
.table-toolbar {
  display: flex; align-items: center; justify-content: space-between; gap: 14px; flex-wrap: wrap;
  padding: 16px 26px; border-bottom: 1px solid var(--line);
}
.toolbar-left { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; flex: 1; min-width: 0; }
.search-box { width: min(300px, 100%); --el-input-height: 36px; }
.chip-group { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.workspace .chip {
  padding: 5px 11px; border-radius: 99px; font-size: 12px;
  background: var(--wash); color: var(--muted); border: 1px solid transparent;
  font-variant-numeric: tabular-nums; white-space: nowrap;
}
.workspace .chip:hover { color: var(--ink); border-color: #d5d1c7; }
.workspace .chip[aria-pressed=true] { background: var(--ink); color: var(--surface); border-color: var(--ink); }
.workspace .chip.warn { background: var(--amber-tint); color: var(--amber); }
.workspace .chip.warn[aria-pressed=true] { background: var(--amber); color: var(--surface); border-color: var(--amber); }
.mask-toggle {
  display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--muted);
  cursor: pointer; user-select: none; white-space: nowrap;
}
.mask-toggle input { margin: 0; }
.dp-table {
  --el-table-bg-color: var(--surface);
  --el-table-tr-bg-color: var(--surface);
  --el-table-header-bg-color: var(--wash);
  --el-table-header-text-color: var(--muted);
  --el-table-row-hover-bg-color: #f8f5ee;
  --el-table-border-color: var(--line);
  --el-table-text-color: var(--ink);
  width: 100%;
}
.dp-table :deep(th.el-table__cell) { font-size: 12px; font-weight: 600; padding: 11px 0; }
.dp-table :deep(td.el-table__cell) { padding: 12px 0; }
.dp-table :deep(.cell) { padding-inline: 16px; }
.workspace .user-trigger {
  display: flex; align-items: center; gap: 11px; width: 100%; min-width: 0; text-align: left;
  padding: 2px 4px; margin: -2px -4px; border-radius: 6px;
}
.workspace .user-trigger:hover strong { color: var(--accent); text-decoration: underline; }
.user-meta { display: flex; flex-direction: column; min-width: 0; }
.user-title-row { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.sub-line { font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }
.pending-pill {
  font-size: 11px; padding: 1px 7px; border-radius: 99px;
  background: var(--amber-tint); color: var(--amber); font-weight: 500; white-space: nowrap;
}
.tabular { font-variant-numeric: tabular-nums; }
.muted-text { color: var(--muted); font-size: 13px; }
.self-tag { font-size: 12px; color: var(--muted); padding-left: 4px; white-space: nowrap; }
.tag-list { display: flex; flex-wrap: wrap; gap: 5px; }
.tag {
  display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 12px; white-space: nowrap;
}
.tag.accent { background: var(--tint); color: var(--accent); }
.tag.neutral { background: var(--wash); color: var(--muted); }
.tag.outline { background: var(--paper); border: 1px solid var(--line); color: #49473f; }
.status-dot { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; white-space: nowrap; }
.status-dot::before { content: ''; width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
.status-dot.ok { color: var(--green); }
.status-dot.off { color: var(--muted); }
.icon-ops { display: inline-flex; align-items: center; justify-content: flex-end; gap: 4px; }
.workspace .icon-btn {
  display: inline-grid; place-items: center; width: 32px; height: 32px; border-radius: 5px;
  color: var(--muted); transition: background 0.14s ease, color 0.14s ease;
}
.workspace .icon-btn:hover { background: var(--tint); color: var(--accent); }
.workspace .icon-btn.alert { color: var(--amber); background: var(--amber-tint); }
.workspace .icon-btn.alert:hover { background: #f5dfb8; color: var(--amber); }
.workspace .icon-btn.danger:hover { background: #fbecee; color: #b63644; }
.workspace .code-pill {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 2px 8px; border-radius: 4px; background: var(--paper); border: 1px solid var(--line);
  font-size: 12px; color: #49473f;
}
.workspace .code-pill .copy-icon { font-size: 13px; color: var(--muted); }
.workspace .code-pill:hover { border-color: var(--accent); color: var(--accent); }
.workspace .code-pill:hover .copy-icon { color: var(--accent); }
.table-foot {
  display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
  padding: 12px 26px; font-size: 12px; color: var(--muted);
  border-top: 1px solid var(--line); background: #faf9f599;
}
@media (max-width: 650px) {
  .admin-nav { gap: 16px; padding-inline: 14px; }
  .admin-nav a { padding-block: 14px; font-size: 13px; }
  .admin-nav .el-icon { display: none; }
  .table-toolbar, .table-foot { padding-inline: 14px; }
  .search-box { width: 100%; }
}
</style>
