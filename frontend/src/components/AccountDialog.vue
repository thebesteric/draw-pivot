<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { ElButton, ElDialog, ElInput, ElMessage } from 'element-plus'
import { errorMessage } from '../api'
import { deleteUserAvatar, uploadUserAvatar, validateAvatarFile } from '../api/avatars'
import { createUser, resetPassword, setAdmin, updateUserProfile } from '../api/rbac'
import type { User } from '../types/rbac'
import { validateCnPhone } from '../utils/user'
import UserAvatar from './UserAvatar.vue'

const props = defineProps<{
  action: { kind: 'create' } | { kind: 'profile' | 'reset' | 'admin'; user: User }
}>()
const emit = defineEmits<{ close: []; saved: [] }>()
const action = props.action
const targetUser = action.kind === 'create' ? undefined : action.user

const title = action.kind === 'create'
  ? '创建用户'
  : action.kind === 'profile'
    ? '编辑用户资料'
    : action.kind === 'reset'
      ? '重置密码'
      : action.user.is_admin ? '撤销管理员' : '设为管理员'

const username = ref(targetUser?.username ?? '')
const displayName = ref(targetUser?.display_name ?? '')
const phone = ref(targetUser?.phone ?? '')
const password = ref('')
const confirm = ref('')
const fileInput = ref<HTMLInputElement>()
const avatarFile = ref<File | null>(null)
const previewUrl = ref<string | null>(null)
const clearedAvatar = ref(false)
const saving = ref(false)
const error = ref('')

const phoneError = computed(() => (action.kind === 'create' || action.kind === 'profile')
  ? validateCnPhone(phone.value)
  : null)

const invalid = computed(() => {
  if (action.kind === 'admin') return false
  if (action.kind === 'profile') return Boolean(phoneError.value)
  if (action.kind === 'create') {
    return !username.value.trim() || password.value.length < 8 || Boolean(phoneError.value)
  }
  return password.value.length < 8 || !confirm.value
})

const hasShownAvatar = computed(() => Boolean(previewUrl.value || (!clearedAvatar.value && targetUser?.avatar_key)))

/** 选择头像后做本地格式和大小校验，并生成临时预览地址。 */
function pickAvatar() {
  const file = fileInput.value?.files?.[0]
  if (fileInput.value) fileInput.value.value = ''
  if (!file) return
  const problem = validateAvatarFile(file)
  if (problem) {
    error.value = problem
    return
  }
  error.value = ''
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  avatarFile.value = file
  previewUrl.value = URL.createObjectURL(file)
  clearedAvatar.value = false
}

/** 清除当前选择的头像或标记移除已有头像。 */
function clearAvatar() {
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
  previewUrl.value = null
  avatarFile.value = null
  clearedAvatar.value = true
}

onBeforeUnmount(() => {
  if (previewUrl.value) URL.revokeObjectURL(previewUrl.value)
})

/** 按操作类型提交对应字段，创建账号时若附带头像则顺次完成上传。 */
async function submit() {
  if (saving.value || invalid.value) return
  if (action.kind === 'reset' && password.value !== confirm.value) {
    error.value = '两次输入的新密码不一致'
    return
  }
  saving.value = true
  error.value = ''
  try {
    if (action.kind === 'create') {
      const created = await createUser({
        username: username.value.trim(),
        password: password.value,
        display_name: displayName.value.trim() || null,
        phone: phone.value.trim() || null,
      })
      if (avatarFile.value) {
        try {
          await uploadUserAvatar(created.id, avatarFile.value)
        } catch (uploadCause) {
          ElMessage.warning('用户已创建，但头像上传失败：' + errorMessage(uploadCause))
          emit('saved')
          return
        }
      }
      ElMessage.success('用户已创建')
    } else if (action.kind === 'profile') {
      await updateUserProfile(action.user.id, displayName.value.trim() || null, phone.value.trim() || null)
      if (avatarFile.value) {
        await uploadUserAvatar(action.user.id, avatarFile.value)
      } else if (clearedAvatar.value && action.user.avatar_key) {
        await deleteUserAvatar(action.user.id)
      }
      ElMessage.success('用户资料已更新')
    } else if (action.kind === 'reset') {
      await resetPassword(action.user.id, password.value)
      ElMessage.success('密码已重置')
    } else {
      await setAdmin(action.user.id, !action.user.is_admin)
      ElMessage.success('管理员身份已更新')
    }
    emit('saved')
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <ElDialog class="project-dialog" :title="title" :model-value="true"
    :width="action.kind === 'create' || action.kind === 'profile' ? 'min(520px, 92vw)' : 'min(440px, 92vw)'"
    align-center :close-on-click-modal="false" :show-close="!saving" :close-on-press-escape="!saving"
    @close="emit('close')">
    <form @submit.prevent="submit">
      <template v-if="action.kind === 'create' || action.kind === 'profile'">
        <div class="avatar-row">
          <UserAvatar :user-id="targetUser?.id" :avatar-key="clearedAvatar ? null : targetUser?.avatar_key"
            :preview-url="previewUrl" :name="displayName" :username="username" :size="60" />
          <div class="avatar-controls">
            <div class="avatar-label">
              用户头像 <small>（非必填）</small>
            </div>
            <div class="avatar-buttons">
              <input ref="fileInput" type="file" accept="image/png,image/jpeg,image/webp" hidden aria-label="选择用户头像"
                @change="pickAvatar" />
              <ElButton size="small" :disabled="saving" @click="fileInput?.click()">
                {{ hasShownAvatar ? '更换图片' : '上传图片' }}
              </ElButton>
              <ElButton v-if="hasShownAvatar" size="small" link type="danger" :disabled="saving" @click="clearAvatar">
                恢复默认
              </ElButton>
            </div>
            <p class="avatar-hint">支持 PNG、JPG、WebP，不超过 2 MiB；留空则显示首字徽章。</p>
          </div>
        </div>

        <div class="field-grid">
          <div class="field-item">
            <label for="account">用户名</label>
            <ElInput id="account" v-model="username" maxlength="64" autocomplete="off" :disabled="action.kind === 'profile'" />
          </div>
          <div v-if="action.kind === 'create'" class="field-item">
            <label for="initial-password">初始密码</label>
            <ElInput id="initial-password" v-model="password" type="password" autocomplete="new-password"
              maxlength="256" placeholder="至少 8 个字符" show-password />
          </div>
          <div class="field-item">
            <label for="display-name">用户姓名 <small>（非必填）</small></label>
            <ElInput id="display-name" v-model="displayName" maxlength="64" placeholder="如：林清浅" clearable />
          </div>
          <div class="field-item">
            <label for="phone">手机号 <small>（非必填）</small></label>
            <ElInput id="phone" v-model="phone" maxlength="11" placeholder="11 位中国大陆手机号" clearable />
            <p v-if="phoneError" class="field-error">{{ phoneError }}</p>
          </div>
        </div>
        <p class="foot-note">
          {{ action.kind === 'create'
            ? '新账号默认为普通用户，创建后可在列表中分配业务角色与权限。'
            : '管理员保存后立即生效，不会影响该用户的密码、授权或登录会话。' }}
        </p>
      </template>

      <template v-else>
        <strong>{{ action.user.display_name ? `${action.user.display_name} (@${action.user.username})` : action.user.username }}</strong>
        <p v-if="action.kind === 'admin'">
          {{ action.user.is_admin ? '撤销后，该用户将无法进入管理后台。' : '该用户将能创建用户、审核普通用户资料、重置普通用户密码，以及管理角色、资源和授权。' }}
        </p>
        <template v-else>
          <label for="initial-password">新密码</label>
          <ElInput id="initial-password" v-model="password" type="password" autocomplete="new-password"
            maxlength="256" placeholder="至少 8 个字符" show-password />
          <label for="confirm-reset">确认新密码</label>
          <ElInput id="confirm-reset" v-model="confirm" type="password" autocomplete="new-password" maxlength="256" />
        </template>
        <p>确认后，该用户需要在所有设备上重新登录。</p>
      </template>

      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="dialog-actions">
        <ElButton :disabled="saving" @click="emit('close')">取消</ElButton>
        <ElButton native-type="submit" type="primary" :loading="saving" :disabled="invalid">
          {{ action.kind === 'profile' ? '保存修改' : title }}
        </ElButton>
      </div>
    </form>
  </ElDialog>
</template>

<style scoped>
.avatar-row {
  display: flex; align-items: center; gap: 16px; padding: 14px 16px; margin-bottom: 16px;
  border-radius: 6px; background: var(--paper); border: 1px solid var(--line);
}
.avatar-controls { min-width: 0; flex: 1; }
.avatar-label { font-size: 13px; font-weight: 500; color: var(--ink); }
.avatar-label small, label small { color: var(--muted); font-weight: 400; }
.avatar-buttons { display: flex; align-items: center; gap: 10px; margin-top: 8px; }
.avatar-hint { margin-top: 6px; font-size: 12px; line-height: 1.5; }
.field-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 14px 16px; }
.field-item label { margin: 0 0 7px; font-size: 13px; }
.field-error { color: #b63644; font-size: 12px; margin-top: 5px; }
.foot-note { margin-top: 14px; font-size: 12px; color: var(--muted); }
form > label { margin-top: 16px; }
strong { overflow-wrap: anywhere; }
@media (max-width: 560px) {
  .field-grid { grid-template-columns: minmax(0, 1fr); }
}
</style>
