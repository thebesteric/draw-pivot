<script setup lang="ts">
import { computed, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElButton, ElIcon } from 'element-plus'
import { Plus, User, Key, Grid, Collection } from '@element-plus/icons-vue'
import FontLibrary from '../components/FontLibrary.vue'
import { loadDirectory } from '../api/rbac'
import AccessDialog from '../components/AccessDialog.vue'
import AccountDialog from '../components/AccountDialog.vue'
import ResourceDialog from '../components/ResourceDialog.vue'
import { useQuery } from '../composables/useQuery'
import { useAuth } from '../stores/auth'

const auth = useAuth()
const route = useRoute()
const root = computed(() => auth.user?.username === 'root')
const sections = [
  { key: 'users', label: '用户管理', path: '/admin', icon: User },
  { key: 'roles', label: '角色管理', path: '/admin/roles', icon: Key },
  { key: 'resources', label: '资源管理', path: '/admin/resources', icon: Grid },
  { key: 'fonts', label: '字体库', path: '/admin/fonts', icon: Collection },
] as const
const tab = computed(() => route.params.section || 'users')
const account = ref<InstanceType<typeof AccountDialog>['$props']['action']>()
const access = ref<InstanceType<typeof AccessDialog>['$props']['action']>()
const resource = ref(false)
const { data, loading, error, reload } = useQuery(async signal => tab.value === 'fonts' ? null : loadDirectory(signal))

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
      <div class="subtitle">{{ root ? '超级管理员' : '管理员' }} · {{ auth.user?.username }}</div>
    </div>
    <ElButton v-if="tab === 'users'" type="primary" :icon="Plus" :disabled="!data"
      @click="account = { kind: 'create' }">创建用户</ElButton>
    <ElButton v-else-if="tab === 'roles'" type="primary" :icon="Plus" :disabled="!data"
      @click="access = { kind: 'role' }">新建角色</ElButton>
    <ElButton v-else-if="tab === 'resources'" type="primary" :icon="Plus" :disabled="!data" @click="resource = true">登记资源</ElButton>
  </div>
  <section class="surface collection" :aria-busy="loading" aria-label="管理后台">
    <nav class="admin-nav" aria-label="管理导航">
      <RouterLink v-for="item in sections" :key="item.key" :to="item.path"
        :aria-current="tab === item.key ? 'page' : undefined">
        <ElIcon><component :is="item.icon" /></ElIcon>{{ item.label }}
      </RouterLink>
    </nav>
    <FontLibrary v-if="tab === 'fonts'" />
    <div v-else-if="loading" class="entry">正在加载…</div>
    <div v-else-if="error" class="entry" role="alert">{{ error }} <ElButton @click="reload">重试</ElButton></div>
    <template v-else-if="data">
      <template v-if="tab === 'users'">
        <div v-for="user in data.users" :key="user.id" class="entry">
          <span class="avatar" aria-hidden="true">{{ [...user.username][0]?.toUpperCase() }}</span>
          <strong>{{ user.username }}</strong>
          <span :class="['note', { admin: user.is_admin }]">
            {{ !user.is_admin ? '普通用户' : user.username === 'root' ? '超级管理员' : '管理员' }}
          </span>
          <span v-if="user.id === auth.user?.id" class="note">当前账号</span>
          <!-- 后台不操作本人或 root，其他管理员仅允许 root 管理。 -->
          <div v-else-if="user.username !== 'root' && (root || !user.is_admin)" class="actions">
            <ElButton link type="primary" @click="access = { kind: 'grants', user }">授权</ElButton>
            <ElButton link type="primary" @click="account = { kind: 'reset', user }">重置密码</ElButton>
            <ElButton v-if="root" link :type="user.is_admin ? 'danger' : 'primary'"
              @click="account = { kind: 'admin', user }">{{ user.is_admin ? '撤销管理员' : '设为管理员' }}</ElButton>
          </div>
        </div>
      </template>
      <template v-else-if="tab === 'roles'">
        <div v-if="!data.roles.length" class="empty">暂无业务角色。可先登记资源，再新建角色分配权限。</div>
        <div v-for="role in data.roles" :key="role.id" class="entry">
          <div>
            <strong>{{ role.role_name }}</strong>
            <p v-if="role.role_desc">{{ role.role_desc }}</p>
            <p>{{ data.resources.filter(r => role.resource_ids.includes(r.id)).map(r => r.resource_name).join('、') || '暂无资源' }}</p>
          </div>
          <ElButton link type="primary" @click="access = { kind: 'role', role }">编辑权限</ElButton>
        </div>
      </template>
      <template v-else>
        <div v-if="!data.resources.length" class="empty">暂无资源。点击「登记资源」添加业务菜单或按钮。</div>
        <div v-for="item in data.resources" :key="item.id" class="entry">
          <span class="note admin">{{ item.resource_type === 'menu' ? '菜单' : item.resource_type === 'button' ? '按钮' : item.resource_type }}</span>
          <div>
            <strong>{{ item.resource_name }}</strong>
            <p><code>{{ item.resource_value }}</code></p>
            <p v-if="item.description">{{ item.description }}</p>
          </div>
        </div>
      </template>
      <AccessDialog v-if="access" :action="access" :roles="data.roles" :resources="data.resources"
        @close="access = undefined" @saved="saved" />
      <AccountDialog v-if="account" :action="account" @close="account = undefined" @saved="saved" />
      <ResourceDialog v-if="resource" @close="resource = false" @saved="saved" />
    </template>
  </section>
</template>

<style scoped>
.subtitle { overflow-wrap: anywhere; display: block; }
.admin-nav { display: flex; gap: 32px; padding: 0 26px; border-bottom: 1px solid var(--line); }
.admin-nav a { display: flex; align-items: center; gap: 7px; padding: 18px 0; color: var(--muted); border-bottom: 2px solid transparent; }
.admin-nav a[aria-current=page] { color: var(--accent); border-color: currentColor; font-weight: 600; }
.entry { display: flex; gap: 12px; align-items: center; min-height: 70px; padding: 16px 26px; overflow-wrap: anywhere; }
.entry + .entry { border-top: 1px solid var(--line); }
.entry > .el-button, .actions, .note:last-child { margin-left: auto; }
.actions { display: flex; flex: none; align-items: center; }
.entry .el-button.is-link { min-height: 32px; }
.note, .entry p, .empty { color: var(--muted); font-size: 13px; }
.note { white-space: nowrap; }
.admin { background: var(--tint); color: var(--accent); padding: 4px 8px; border-radius: 4px; font-size: 12px; }
.entry p { margin-top: 6px; }
.empty { text-align: center; padding: 84px 16px; }
@media (max-width: 650px) {
  .entry { padding-inline: 14px; gap: 8px; flex-wrap: wrap; }
  .entry strong { max-width: 46vw; }
  .actions { width: 100%; justify-content: flex-end; }
  .admin-nav { gap: 10px; justify-content: space-between; padding-inline: 14px; }
  .admin-nav a { padding-block: 16px; font-size: 13px; }
  .admin-nav .el-icon { display: none; }
}
</style>
