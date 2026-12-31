<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { ElButton, ElDialog, ElInput, ElMessage } from 'element-plus'
import { errorCode, errorMessage } from '../api'
import { createProject, updateProject } from '../api/projects'
import type { ProjectAction, ProjectDetail } from '../types/project'

const props = defineProps<{ action: ProjectAction }>()
const emit = defineEmits<{ close: []; saved: [project: ProjectDetail]; stale: [] }>()
const action = props.action
const name = ref(action.kind === 'rename' ? action.project.name : '')
const title = action.kind === 'create' ? '新建项目' : action.kind === 'rename'
  ? '重命名项目' : action.project.is_completed ? '重新打开' : '标记完成'
const confirmLabel = action.kind === 'create' ? '创建项目' : action.kind === 'rename' ? '保存修改' : title
const input = ref<InstanceType<typeof ElInput>>()
const saving = ref(false)
const error = ref('')
const invalid = computed(() => action.kind !== 'toggle' && (!name.value.trim() ||
  (action.kind === 'rename' && name.value.trim() === action.project.name)))

/** 在弹窗挂载后聚焦输入框，重命名时选中原名。 */
async function focusName() {
  await nextTick()
  input.value?.focus()
  if (action.kind === 'rename') input.value?.select()
}

/** 提交期间阻止重复操作，版本过期时重新读取项目而不自动覆盖。 */
async function submit() {
  if (invalid.value || saving.value) return
  saving.value = true
  error.value = ''
  try {
    const result = action.kind === 'create'
      ? await createProject(name.value.trim())
      : await updateProject(action.project, action.kind === 'rename'
          ? { name: name.value.trim() } : { is_completed: !action.project.is_completed })
    ElMessage.success(action.kind === 'create' ? '项目已创建' : action.kind === 'rename'
      ? '项目名称已更新' : result.is_completed ? '项目已标记完成' : '项目已重新打开')
    emit('saved', result)
  } catch (cause) {
    if (['PROJECT_VERSION_CONFLICT', 'PROJECT_NOT_FOUND', 'PROJECT_READ_ONLY'].includes(errorCode(cause) ?? '')) {
      ElMessage.warning(errorMessage(cause))
      emit('stale')
    } else {
      error.value = errorMessage(cause)
    }
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <ElDialog class="project-dialog" :model-value="true" :title="title" width="min(440px, 92vw)"
    align-center :close-on-click-modal="false" :show-close="!saving" :close-on-press-escape="!saving"
    @opened="focusName" @close="emit('close')">
    <form @submit.prevent="submit">
      <template v-if="action.kind !== 'toggle'">
        <label for="project-name">项目名称</label>
        <ElInput id="project-name" v-model="name" maxlength="200" placeholder="请输入项目名称" size="large"
          :disabled="saving" @input="error = ''" />
      </template>
      <template v-else>
        <strong>{{ action.project.name }}</strong>
        <p>{{ action.project.is_completed ? '重新打开后可以继续设计，已有资料和历史记录会保留。'
          : '标记完成后，设计阶段保持不变。如需继续设计，可随时重新打开。' }}</p>
      </template>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <div class="dialog-actions">
        <ElButton :disabled="saving" @click="emit('close')">取消</ElButton>
        <ElButton type="primary" native-type="submit" :loading="saving" :disabled="invalid">{{ confirmLabel }}</ElButton>
      </div>
    </form>
  </ElDialog>
</template>
