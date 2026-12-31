<script setup lang="ts">
import { ref } from 'vue'
import { ElButton, ElDialog, ElInput, ElMessage } from 'element-plus'
import { errorMessage } from '../api'
import { createResource } from '../api/rbac'

const emit = defineEmits<{ close: []; saved: [] }>()
const kind = ref('menu')
const name = ref('')
const value = ref('')
const description = ref('')
const saving = ref(false)
const error = ref('')

/** 登记资源定义，具体页面或按钮由业务代码按类型和标识校验。 */
async function submit() {
  if (saving.value || !name.value.trim() || !value.value.trim()) return
  saving.value = true
  try {
    await createResource({
      resource_type: kind.value, resource_name: name.value.trim(),
      resource_value: value.value.trim(), description: description.value.trim() || null,
    })
    ElMessage.success('资源已登记')
    emit('saved')
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <ElDialog class="project-dialog" title="登记资源" :model-value="true" width="min(460px, 92vw)" align-center
    :close-on-click-modal="false" :show-close="!saving" :close-on-press-escape="!saving" @close="emit('close')">
    <form @submit.prevent="submit">
      <div class="kinds">
        <label><input v-model="kind" type="radio" value="menu" /> 菜单</label>
        <label><input v-model="kind" type="radio" value="button" /> 按钮</label>
      </div>
      <label for="resource-name">资源名称</label>
      <ElInput id="resource-name" v-model="name" maxlength="128" />
      <label for="resource-value">{{ kind === 'menu' ? '菜单路径' : '按钮标识' }}</label>
      <ElInput id="resource-value" v-model="value" maxlength="512" :placeholder="kind === 'menu' ? '/reports' : 'report:export'" />
      <label for="resource-desc">资源说明</label>
      <ElInput id="resource-desc" v-model="description" maxlength="256" placeholder="选填" />
      <p>登记后可分配给角色或用户。对应功能需在业务代码中接入权限检查。</p>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="dialog-actions">
        <ElButton :disabled="saving" @click="emit('close')">取消</ElButton>
        <ElButton native-type="submit" type="primary" :loading="saving"
          :disabled="!name.trim() || !value.trim()">登记资源</ElButton>
      </div>
    </form>
  </ElDialog>
</template>

<style scoped>
.kinds { display: flex; gap: 22px; }
.kinds label { display: flex; align-items: center; gap: 7px; cursor: pointer; }
.kinds input { margin: 0; }
form > label { margin-top: 14px; }
</style>
