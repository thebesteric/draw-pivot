<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElButton, ElDialog, ElIcon, ElMessage } from 'element-plus'
import { UploadFilled } from '@element-plus/icons-vue'
import { errorMessage } from '../api'
import { uploadFile } from '../api/workspace'
import { categories, type Category, type ProjectFile } from '../types/workspace'
import { fileSize, fileTypes } from '../utils/files'
import MaterialHint from './MaterialHint.vue'

const props = defineProps<{ projectId: string; category: Category; attach: boolean }>()
const emit = defineEmits<{ close: []; saved: [file: ProjectFile] }>()
const category = ref(props.category)
const file = ref<File>()
const pending = ref(false)
const error = ref('')
const percent = ref(0)
const accept = computed(() => fileTypes[category.value])

/** 选择资料时立即提示类型错误，服务端另行验证文件头和大小。 */
function choose(selected?: File) {
  if (pending.value || !selected) return
  file.value = undefined
  if (!selected.size) error.value = '不能上传空文件'
  else if (!accept.value.split(',').some(ext => selected.name.toLowerCase().endsWith(ext))) {
    error.value = '文件类型与当前资料类别不匹配'
  } else {
    file.value = selected
    error.value = ''
  }
}

/** 允许在提示错误后重新选择同一文件。 */
function browse(event: Event) {
  const input = event.target as HTMLInputElement
  choose(input.files?.[0])
  input.value = ''
}

/** 上传完成再通知工作台引用新文件，避免在本地生成未保存的资料记录。 */
async function submit() {
  if (pending.value || !file.value) return
  pending.value = true
  percent.value = 0
  error.value = ''
  try {
    const result = await uploadFile(props.projectId, file.value, category.value, value => { percent.value = value })
    ElMessage.success(props.attach ? '资料已保存，发送后将关联留言' : '资料已上传')
    emit('saved', result)
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    pending.value = false
  }
}
</script>

<template>
  <ElDialog class="project-dialog" :model-value="true" :title="attach ? '添加附件' : '上传资料'"
    width="min(470px, 94vw)" align-center :close-on-click-modal="false" :close-on-press-escape="!pending"
    :show-close="!pending" @close="emit('close')">
    <form @submit.prevent="submit">
      <div class="category-label">
        <label for="category">资料类别</label>
        <MaterialHint :category="category" />
      </div>
      <select id="category" v-model="category" class="field-control" :disabled="pending" @change="file = undefined; error = ''">
        <option v-for="(label, key) in categories" :key="key" :value="key">{{ label }}</option>
      </select>
      <label class="dropzone" @dragover.prevent @drop.prevent="choose($event.dataTransfer?.files[0])">
        <input type="file" aria-label="选择文件" :accept="accept" :disabled="pending" @change="browse" />
        <ElIcon><UploadFilled /></ElIcon>
        <strong>{{ file?.name ?? '点击选择文件，或拖动文件到这里' }}</strong>
        <small>{{ file ? fileSize(file.size) : accept.replaceAll(',', '  ') }}</small>
      </label>
      <p v-if="error" class="error" role="alert">{{ error }}</p>
      <p v-else>{{ attach ? '文件先保存到项目资料，发送留言后建立关联。' : '同名文件会分别保存，已有原件不会被覆盖。' }}</p>
      <div class="dialog-actions">
        <ElButton :disabled="pending" @click="emit('close')">取消</ElButton>
        <ElButton type="primary" native-type="submit" :loading="pending" :disabled="!file">
          {{ pending ? '上传中 ' + percent + '%' : attach ? '上传并引用' : '确认上传' }}
        </ElButton>
      </div>
    </form>
  </ElDialog>
</template>
