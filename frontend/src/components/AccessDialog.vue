<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { ElButton, ElDialog, ElInput, ElMessage } from 'element-plus'
import { errorMessage } from '../api'
import { saveGrants, saveRole, userGrants } from '../api/rbac'
import { useQuery } from '../composables/useQuery'
import type { Resource, Role, User } from '../types/rbac'

const props = defineProps<{
  action: { kind: 'grants'; user: User } | { kind: 'role'; role?: Role }
  roles: Role[]
  resources: Resource[]
}>()
const emit = defineEmits<{ close: []; saved: [] }>()
const action = props.action
const role = action.kind === 'role' ? action.role : undefined
const title = action.kind === 'grants'
  ? '用户授权 · ' + action.user.username : role ? '角色权限 · ' + role.role_name : '新建角色'
const name = ref('')
const description = ref('')
const saving = ref(false)
const error = ref('')
const { data: grants, error: loadError, reload } = useQuery(async signal => {
  if (action.kind === 'grants') return reactive(await userGrants(action.user.id, signal))
  return reactive({ role_ids: [] as string[], resource_ids: [...(role?.resource_ids ?? [])] })
})
const invalid = computed(() => !grants.value || (action.kind === 'role' && !role && !name.value.trim()))

/** 根据当前勾选的角色提示继承来源，允许同一资源另外直接授予。 */
function inherited(id: string) {
  return props.roles.some(item => grants.value?.role_ids.includes(item.id) && item.resource_ids.includes(id))
}

/** 按对话框用途分别提交，加载失败时禁止用空集合覆盖已有授权。 */
async function submit() {
  if (!grants.value || invalid.value || saving.value) return
  saving.value = true
  error.value = ''
  try {
    if (action.kind === 'grants') await saveGrants(action.user.id, grants.value)
    else await saveRole(role?.id, name.value.trim(), description.value.trim(), grants.value.resource_ids)
    ElMessage.success('权限已保存')
    emit('saved')
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <ElDialog class="project-dialog" :title="title" :model-value="true" width="min(500px, 92vw)" align-center
    :close-on-click-modal="false" :show-close="!saving" :close-on-press-escape="!saving" @close="emit('close')">
    <p v-if="loadError" role="alert">{{ loadError }} <ElButton link @click="reload">重试</ElButton></p>
    <form v-else-if="grants" @submit.prevent="submit">
      <template v-if="action.kind === 'grants'">
        <fieldset>
          <legend>角色</legend>
          <p v-if="!roles.length">暂无角色，可在角色管理中新建。</p>
          <label v-for="item in roles" :key="item.id" class="choice">
            <input v-model="grants.role_ids" type="checkbox" :value="item.id" />
            {{ item.role_name }}
          </label>
        </fieldset>
        <p>直接授权独立生效，移除角色后仍会保留。</p>
      </template>
      <template v-else-if="!role">
        <label for="role-name">角色名称</label>
        <ElInput id="role-name" v-model="name" maxlength="128" />
        <label for="role-description">角色说明</label>
        <ElInput id="role-description" v-model="description" maxlength="256" placeholder="选填" />
      </template>
      <fieldset>
        <legend>{{ action.kind === 'grants' ? '直接授权' : '角色资源' }}</legend>
        <p v-if="!resources.length">暂无资源，可在资源管理中登记。</p>
        <label v-for="item in resources" :key="item.id" class="choice">
          <input v-model="grants.resource_ids" type="checkbox" :value="item.id" />
          {{ item.resource_name }}
          <small>{{ item.resource_type === 'menu' ? '菜单' : item.resource_type === 'button' ? '按钮' : item.resource_type }}</small>
          <small v-if="inherited(item.id)">角色已授予</small>
        </label>
      </fieldset>
      <p>这里分配的是业务资源。项目仍按成员权限开放，管理员身份由 root 单独设置。</p>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="dialog-actions">
        <ElButton :disabled="saving" @click="emit('close')">取消</ElButton>
        <ElButton native-type="submit" type="primary" :loading="saving" :disabled="invalid">
          保存权限
        </ElButton>
      </div>
    </form>
  </ElDialog>
</template>

<style scoped>
form > label, fieldset { display: block; margin: 16px 0 8px; }
fieldset { padding: 0; border: 0; max-height: 26vh; overflow: auto; }
legend { margin-bottom: 6px; font-weight: 600; }
form p { margin-top: 12px; font-size: 13px; line-height: 1.6; }
fieldset label.choice { display: flex; gap: 8px; align-items: center; margin: 0; padding: 8px 0; cursor: pointer; overflow-wrap: anywhere; }
input[type="checkbox"] { width: 16px; height: 16px; margin: 0; accent-color: var(--el-color-primary); flex: none; }
small { color: var(--muted); font-weight: 400; flex: none; }
</style>
