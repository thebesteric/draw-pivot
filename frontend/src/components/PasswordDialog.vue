<script setup lang="ts">
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElButton, ElDialog, ElInput, ElMessage } from 'element-plus'
import { changePassword, errorMessage } from '../api'
import { useAuth } from '../stores/auth'

const emit = defineEmits<{ close: [] }>()
const router = useRouter()
const auth = useAuth()
const current = ref('')
const password = ref('')
const confirm = ref('')
const saving = ref(false)
const error = ref('')

/** 验证两次输入，提交成功后清除身份并回到登录页。 */
async function submit() {
  if (saving.value) return
  if (password.value !== confirm.value) {
    error.value = '两次输入的新密码不一致'
    return
  }
  saving.value = true
  try {
    await changePassword(current.value, password.value)
    auth.user = null
    ElMessage.success('密码已修改，请重新登录')
    await router.replace('/login')
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <ElDialog class="project-dialog" title="修改密码" :model-value="true" width="min(420px, 92vw)" align-center
    :close-on-click-modal="false" :close-on-press-escape="!saving" :show-close="!saving" @close="emit('close')">
    <form @submit.prevent="submit">
      <p>修改后，所有设备都需要重新登录。</p>
      <label for="old-password">当前密码</label>
      <ElInput id="old-password" v-model="current" type="password" autocomplete="current-password" maxlength="256" />
      <label for="new-password">新密码</label>
      <ElInput id="new-password" v-model="password" type="password" autocomplete="new-password"
        maxlength="256" placeholder="至少 8 个字符" show-password />
      <label for="confirm-password">确认新密码</label>
      <ElInput id="confirm-password" v-model="confirm" type="password" autocomplete="new-password" maxlength="256" />
      <p v-if="error" role="alert" class="error">{{ error }}</p>
      <div class="dialog-actions">
        <ElButton :disabled="saving" @click="emit('close')">取消</ElButton>
        <ElButton native-type="submit" type="primary" :loading="saving"
          :disabled="!current || password.length < 8 || !confirm">确认修改</ElButton>
      </div>
    </form>
  </ElDialog>
</template>

<style scoped>
form label { display: block; margin-top: 16px; }
</style>
