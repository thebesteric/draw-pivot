<script setup lang="ts">
import { computed, ref, onMounted, onUnmounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElConfigProvider, ElIcon, ElMessage } from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import { SwitchButton, FolderOpened, Key, Switch, ArrowDown, Back, Collection, User } from '@element-plus/icons-vue'
import PasswordDialog from '../components/PasswordDialog.vue'
import ProfileDialog from '../components/ProfileDialog.vue'
import UserAvatar from '../components/UserAvatar.vue'
import Brand from '../components/Brand.vue'
import { useAuth } from '../stores/auth'
import { errorMessage } from '../api'
import { displayLabel } from '../utils/user'

const auth = useAuth()
const router = useRouter()
const route = useRoute()
const leaving = ref(false)
const changingPassword = ref(false)
const editingProfile = ref(false)
const inAdmin = computed(() => route.name === 'admin')
const account = ref<HTMLElement>()
const trigger = ref<HTMLButtonElement>()
const open = ref(false)
const shownName = computed(() => displayLabel(auth.user))

/** 点击或移动焦点到菜单以外时收起账号菜单。 */
function outside(event: Event) {
  if (!account.value?.contains(event.target as Node)) open.value = false
}

/** 按 Escape 后关闭菜单，焦点返回头像。 */
function dismiss() {
  open.value = false
  trigger.value?.focus()
}

onMounted(() => {
  document.addEventListener('pointerdown', outside)
  document.addEventListener('focusin', outside)
})
onUnmounted(() => {
  document.removeEventListener('pointerdown', outside)
  document.removeEventListener('focusin', outside)
})
watch(() => route.path, () => { open.value = false })

/** 退出成功后卸载项目页面，失败时保留当前视图并显示提示。 */
async function logout() {
  if (leaving.value) return
  leaving.value = true
  try {
    await auth.logout()
    await router.replace('/login')
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    leaving.value = false
  }
}
</script>

<template>
  <div class="workspace" :class="{ 'project-room': route.name === 'project' }">
    <header class="site-bar">
      <div class="wrap site-inner">
        <RouterLink to="/projects" aria-label="Draw Pivot 首页"><Brand /></RouterLink>
        <RouterLink v-if="route.name === 'project'" class="back-link" :to="{ name: 'projects', query: route.query }">
          <ElIcon><Back /></ElIcon>返回项目列表
        </RouterLink>
        <RouterLink v-else-if="!inAdmin" class="nav-projects" to="/projects">
          <ElIcon><FolderOpened /></ElIcon>项目管理
        </RouterLink>
        <RouterLink v-else class="back-link" to="/projects">
          <ElIcon><Back /></ElIcon>返回工作台
        </RouterLink>
        <div v-if="route.name === 'project'" id="project-progress"></div>
        <div ref="account" class="account" @keydown.esc="dismiss">
          <button ref="trigger" class="account-trigger" aria-label="账号菜单" aria-controls="account-panel"
            :aria-expanded="open" @click="open = !open">
            <UserAvatar :user-id="auth.user?.id" :avatar-key="auth.user?.avatar_key" :name="auth.user?.display_name"
              :username="auth.user?.username" :size="34" />
            <span class="username">{{ shownName }}</span>
            <ElIcon><ArrowDown /></ElIcon>
          </button>
          <div v-show="open" id="account-panel" class="account-panel">
            <div class="account-info">
              <UserAvatar :user-id="auth.user?.id" :avatar-key="auth.user?.avatar_key" :name="auth.user?.display_name"
                :username="auth.user?.username" :size="38" />
              <div>
                <strong>{{ shownName }}</strong>
                <small v-if="auth.user?.display_name">@{{ auth.user.username }} · {{ !auth.user?.is_admin ? '普通用户' : auth.user.username === 'root' ? '超级管理员' : '管理员' }}</small>
                <small v-else>{{ !auth.user?.is_admin ? '普通用户' : auth.user.username === 'root' ? '超级管理员' : '管理员' }}</small>
              </div>
            </div>
            <RouterLink v-if="auth.user?.is_admin" :to="inAdmin ? '/projects' : '/admin'">
              <ElIcon><Switch /></ElIcon>{{ inAdmin ? '返回工作台' : 'Admin 管理后台' }}
            </RouterLink>
            <button @click="open = false; editingProfile = true"><ElIcon><User /></ElIcon>个人资料</button>
            <RouterLink to="/my-fonts" @click="open = false"><ElIcon><Collection /></ElIcon>我的字体库</RouterLink>
            <button @click="open = false; changingPassword = true"><ElIcon><Key /></ElIcon>修改密码</button>
            <button class="sign-out" :disabled="leaving" @click="logout"><ElIcon><SwitchButton /></ElIcon>退出登录</button>
          </div>
        </div>
      </div>
    </header>
    <PasswordDialog v-if="changingPassword" @close="changingPassword = false" />
    <ProfileDialog v-if="editingProfile" @close="editingProfile = false" />
    <main class="wrap project-body">
      <!-- 不同项目各自挂载，避免上一项目的对话框或历史记录残留。 -->
      <ElConfigProvider :locale="zhCn">
        <RouterView :key="route.path" />
      </ElConfigProvider>
    </main>
  </div>
</template>

<style scoped>
#project-progress { margin-inline: auto; }
#project-progress + .account { margin-left: 0; }
@media (max-width: 1100px) {
  #project-progress { display: none; }
  #project-progress + .account { margin-left: auto; }
}
.site-inner .back-link { margin: 0; white-space: nowrap; }
.account { margin-left: auto; position: relative; min-width: 0; }
.account-trigger, .account-info, .account-panel :is(a, button) { display: flex; align-items: center; gap: 10px; }
.account-trigger .el-icon { color: var(--muted); font-size: 13px; }
.account-trigger[aria-expanded=true] .user-avatar { outline: 2px solid var(--accent); outline-offset: 2px; }
.account-panel {
  position: absolute; top: calc(100% + 12px); right: 0; z-index: 100; width: min(260px, 90vw);
  background: var(--surface); padding: 7px; border: 1px solid var(--line); border-radius: 7px; box-shadow: 0 12px 36px #3225171f;
}
.account-info { padding: 12px 10px 15px; margin-bottom: 6px; border-bottom: 1px solid var(--line); overflow-wrap: anywhere; }
.account-info small { display: block; color: var(--muted); margin-top: 3px; }
.workspace .account-panel :is(a, button) { width: 100%; padding: 11px 12px; border-radius: 4px; }
.workspace .account-panel :is(a, button):hover { background: var(--wash); }
.workspace .account-panel button.sign-out { color: #b63644; }
@media (max-width: 650px) {
  .account-trigger .username, .account-trigger .el-icon { display: none; }
}
</style>
