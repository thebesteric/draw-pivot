<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElButton, ElDialog, ElInput, ElMessage } from 'element-plus'
import { errorMessage, updateMyProfile, withdrawMyProfileRequest } from '../api'
import { deleteMyAvatar, uploadMyAvatar, validateAvatarFile } from '../api/avatars'
import { useAuth } from '../stores/auth'
import { validateCnPhone } from '../utils/user'
import UserAvatar from './UserAvatar.vue'

const emit = defineEmits<{ close: [] }>()
const auth = useAuth()

const user = computed(() => auth.user)
const latest = computed(() => user.value?.latest_profile_request ?? null)
const hasPending = computed(() => latest.value?.status === 'pending')
const isAdmin = computed(() => Boolean(user.value?.is_admin))

// 存在待审核申请时预填申请中的值，方便用户查看或再次修改。
const displayName = ref(
  hasPending.value ? (latest.value?.requested_display_name ?? '') : (user.value?.display_name ?? ''),
)
const phone = ref(
  hasPending.value ? (latest.value?.requested_phone ?? '') : (user.value?.phone ?? ''),
)
const fileInput = ref<HTMLInputElement>()
const avatarBusy = ref(false)
const saving = ref(false)
const withdrawing = ref(false)
const error = ref('')

const phoneError = computed(() => validateCnPhone(phone.value))
const unchanged = computed(() => {
  const nextName = displayName.value.trim() || null
  const nextPhone = phone.value.trim() || null
  if (hasPending.value) {
    return nextName === (latest.value?.requested_display_name ?? null)
      && nextPhone === (latest.value?.requested_phone ?? null)
  }
  return nextName === (user.value?.display_name ?? null) && nextPhone === (user.value?.phone ?? null)
})

/** 选择新头像后立即上传生效，无需等待管理员审核。 */
async function onAvatarPicked() {
  const file = fileInput.value?.files?.[0]
  if (fileInput.value) fileInput.value.value = ''
  if (!file || avatarBusy.value) return
  const problem = validateAvatarFile(file)
  if (problem) {
    error.value = problem
    return
  }
  avatarBusy.value = true
  error.value = ''
  try {
    await uploadMyAvatar(file)
    await auth.restore()
    ElMessage.success('头像已更新')
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    avatarBusy.value = false
  }
}

/** 清除当前头像并恢复默认首字徽章。 */
async function removeAvatar() {
  if (avatarBusy.value || !user.value?.avatar_key) return
  avatarBusy.value = true
  error.value = ''
  try {
    await deleteMyAvatar()
    await auth.restore()
    ElMessage.success('已恢复默认头像')
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    avatarBusy.value = false
  }
}

/** 普通用户提交姓名或手机号修改申请，管理员修改直接生效。 */
async function submitProfile() {
  if (saving.value || phoneError.value) return
  saving.value = true
  error.value = ''
  try {
    const result = await updateMyProfile(displayName.value.trim() || null, phone.value.trim() || null)
    await auth.restore()
    ElMessage.success(result.applied ? '个人资料已更新' : '已提交姓名/手机号修改申请，请等待管理员审核')
    if (result.applied) emit('close')
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    saving.value = false
  }
}

/** 撤回待审核申请并恢复为当前生效值。 */
async function withdraw() {
  if (withdrawing.value || !hasPending.value) return
  withdrawing.value = true
  error.value = ''
  try {
    await withdrawMyProfileRequest()
    await auth.restore()
    displayName.value = auth.user?.display_name ?? ''
    phone.value = auth.user?.phone ?? ''
    ElMessage.success('已撤回资料修改申请')
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    withdrawing.value = false
  }
}
</script>

<template>
  <ElDialog class="project-dialog" title="个人资料" :model-value="true" width="min(490px, 92vw)" align-center
    :close-on-click-modal="false" :show-close="!saving && !avatarBusy" :close-on-press-escape="!saving && !avatarBusy"
    @close="emit('close')">
    <div v-if="user" class="profile-body">
      <div class="avatar-card">
        <UserAvatar :user-id="user.id" :avatar-key="user.avatar_key" :name="user.display_name" :username="user.username" :size="64" />
        <div class="avatar-meta">
          <div class="avatar-title">
            <strong>{{ user.display_name || user.username }}</strong>
            <span class="handle">@{{ user.username }}</span>
          </div>
          <div class="avatar-actions">
            <input ref="fileInput" type="file" accept="image/png,image/jpeg,image/webp" hidden aria-label="上传个人头像"
              @change="onAvatarPicked" />
            <ElButton size="small" :loading="avatarBusy" @click="fileInput?.click()">更换头像</ElButton>
            <ElButton v-if="user.avatar_key" size="small" link type="danger" :disabled="avatarBusy"
              @click="removeAvatar">恢复默认</ElButton>
          </div>
          <p class="hint">头像修改立即生效。支持 PNG、JPG、WebP，不超过 2 MiB。</p>
        </div>
      </div>

      <div v-if="latest?.status === 'pending'" class="status-banner pending" role="status">
        <div>
          <strong>资料修改审核中</strong>
          <p>
            申请变更为：姓名「{{ latest.requested_display_name || '（清空）' }}」，手机号「{{ latest.requested_phone || '（清空）' }}」
          </p>
        </div>
        <ElButton size="small" link type="danger" :loading="withdrawing" @click="withdraw">撤回申请</ElButton>
      </div>
      <div v-else-if="latest?.status === 'rejected'" class="status-banner rejected" role="status">
        <div>
          <strong>上次修改申请未通过</strong>
          <p>{{ latest.review_note ? '驳回原因：' + latest.review_note : '管理员未填写驳回原因，你可重新编辑后提交。' }}</p>
        </div>
      </div>

      <form @submit.prevent="submitProfile">
        <label for="self-display-name">用户姓名 <small>（选填）</small></label>
        <ElInput id="self-display-name" v-model="displayName" maxlength="64" placeholder="如：林清浅" clearable />

        <label for="self-phone">手机号 <small>（选填，中国大陆 11 位）</small></label>
        <ElInput id="self-phone" v-model="phone" maxlength="11" placeholder="如：13800138000" clearable />
        <p v-if="phoneError" class="field-error">{{ phoneError }}</p>

        <p class="rule-note">
          {{ isAdmin ? '管理员修改本人姓名与手机号将直接生效。' : '姓名与手机号修改需经管理员审核通过后才会生效；审核期间可重新提交以更新申请内容。' }}
        </p>
        <p v-if="error" class="error" role="alert">{{ error }}</p>

        <div class="dialog-actions">
          <ElButton :disabled="saving || avatarBusy" @click="emit('close')">关闭</ElButton>
          <ElButton native-type="submit" type="primary" :loading="saving" :disabled="Boolean(phoneError) || unchanged || avatarBusy">
            {{ isAdmin ? '保存资料' : hasPending ? '更新审核申请' : '提交审核' }}
          </ElButton>
        </div>
      </form>
    </div>
  </ElDialog>
</template>

<style scoped>
.profile-body { display: flex; flex-direction: column; gap: 16px; }
.avatar-card {
  display: flex; align-items: center; gap: 16px; padding: 14px 16px;
  border-radius: 6px; background: var(--paper); border: 1px solid var(--line);
}
.avatar-meta { min-width: 0; flex: 1; }
.avatar-title { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
.handle { color: var(--muted); font-size: 13px; }
.avatar-actions { display: flex; align-items: center; gap: 10px; margin-top: 8px; }
.avatar-meta .hint { margin-top: 6px; font-size: 12px; line-height: 1.5; }
.status-banner {
  display: flex; align-items: flex-start; justify-content: space-between; gap: 12px;
  padding: 12px 14px; border-radius: 6px; font-size: 13px;
}
.status-banner strong { font-size: 13px; display: block; }
.status-banner p { margin-top: 4px; font-size: 12px; line-height: 1.6; color: inherit; }
.status-banner.pending { background: var(--amber-tint); border: 1px solid #ead1ac; color: var(--amber); }
.status-banner.rejected { background: #fbecee; border: 1px solid #ebc3c8; color: #9c2b37; }
form label { margin-top: 12px; }
form label:first-child { margin-top: 0; }
form label small { color: var(--muted); font-weight: 400; }
.field-error { color: #b63644; font-size: 12px; margin-top: 6px; }
.rule-note { font-size: 12px; color: var(--muted); margin-top: 12px; line-height: 1.6; }
</style>
