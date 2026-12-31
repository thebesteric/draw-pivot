<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElButton, ElDialog, ElInput, ElMessage } from 'element-plus'
import { errorMessage } from '../api'
import { createUser, resetPassword, setAdmin } from '../api/rbac'
import type { User } from '../types/rbac'

const props = defineProps<{ action: { kind: 'create' } | { kind: 'reset' | 'admin'; user: User } }>()
const emit = defineEmits<{ close: []; saved: [] }>()
const action = props.action
const title = action.kind === 'create' ? '创建用户' : action.kind === 'reset' ? '重置密码'
  : action.user.is_admin ? '撤销管理员' : '设为管理员'
const username = ref('')
const password = ref('')
const confirm = ref('')
const saving = ref(false)
const error = ref('')
const invalid = computed(() => action.kind !== 'admin' &&
  (password.value.length < 8 || (action.kind === 'create' ? !username.value.trim() : !confirm.value)))

/** 只提交当前操作允许的字段，身份切换使用打开弹窗时确认的目标值。 */
async function submit() {
  if (saving.value || invalid.value) return
  if (action.kind === 'reset' && password.value !== confirm.value) {
    error.value = '两次输入的新密码不一致'
    return
  }
  saving.value = true
  try {
    if (action.kind === 'create') await createUser(username.value.trim(), password.value)
    else if (action.kind === 'reset') await resetPassword(action.user.id, password.value)
    else await setAdmin(action.user.id, !action.user.is_admin)
    ElMessage.success(action.kind === 'create' ? '用户已创建' : action.kind === 'reset' ? '密码已重置' : '管理员身份已更新')
    emit('saved')
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <ElDialog class="project-dialog" :title="title" :model-value="true" width="min(440px, 92vw)" align-center
    :close-on-click-modal="false" :show-close="!saving" :close-on-press-escape="!saving" @close="emit('close')">
    <form @submit.prevent="submit">
      <template v-if="action.kind === 'create'">
        <label for="account">用户名</label>
        <ElInput id="account" v-model="username" maxlength="64" autocomplete="off" />
      </template>
      <strong v-else>{{ action.user.username }}</strong>
      <p v-if="action.kind === 'admin'">
        {{ action.user.is_admin ? '撤销后，该用户将无法进入管理后台。' : '该用户将能创建用户、重置普通用户密码，以及管理角色、资源和授权。' }}
      </p>
      <template v-else>
        <label for="initial-password">{{ action.kind === 'reset' ? '新密码' : '初始密码' }}</label>
        <ElInput id="initial-password" v-model="password" type="password" autocomplete="new-password"
          maxlength="256" placeholder="至少 8 个字符" show-password />
        <template v-if="action.kind === 'reset'">
          <label for="confirm-reset">确认新密码</label>
          <ElInput id="confirm-reset" v-model="confirm" type="password" autocomplete="new-password" maxlength="256" />
        </template>
      </template>
      <p>{{ action.kind === 'create' ? '新账号默认为普通用户。' : '确认后，该用户需要在所有设备上重新登录。' }}</p>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="dialog-actions">
        <ElButton :disabled="saving" @click="emit('close')">取消</ElButton>
        <ElButton native-type="submit" type="primary" :loading="saving" :disabled="invalid">{{ title }}</ElButton>
      </div>
    </form>
  </ElDialog>
</template>

<style scoped>
form label { margin-top: 16px; }
strong { overflow-wrap: anywhere; }
</style>
