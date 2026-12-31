<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Document, Download, Link, ChatLineSquare, Close, InfoFilled } from '@element-plus/icons-vue'
import { ElButton, ElDialog, ElIcon, ElMessage } from 'element-plus'
import { errorMessage } from '../api'
import { readFile } from '../api/workspace'
import { categories, type ProjectFile } from '../types/workspace'
import { projectTime } from '../utils/project'
import { fileSize, previewType } from '../utils/files'
import CadPreview from './CadPreview.vue'

const props = defineProps<{ projectId: string; file: ProjectFile; writable: boolean }>()
const emit = defineEmits<{ quote: []; locate: []; close: [] }>()
const kind = computed(() => previewType(props.file.original_name, props.file.size_bytes))
const image = ref('')
const text = ref('')
const pending = ref(false)
const downloading = ref(false)
const inspecting = ref(false)
const error = ref('')
let source: Blob | undefined

// 切换原件立即取消读取并释放临时链接，避免不同附件间残留预览。
watch(() => props.file, async (file, _, cleanup) => {
  const controller = new AbortController()
  cleanup(() => {
    controller.abort()
    if (image.value) URL.revokeObjectURL(image.value)
  })
  source = undefined
  image.value = text.value = error.value = ''
  pending.value = !!kind.value
  if (!kind.value) return
  try {
    const blob = await readFile(props.projectId, file, controller.signal)
    if (controller.signal.aborted) return
    source = blob
    if (kind.value === 'text/plain') {
      const content = await blob.text()
      if (!controller.signal.aborted) text.value = content
    } else image.value = URL.createObjectURL(blob.slice(0, blob.size, kind.value))
  } catch (cause) {
    if (!controller.signal.aborted) error.value = errorMessage(cause)
  } finally {
    if (!controller.signal.aborted) pending.value = false
  }
}, { immediate: true })

/** 复制服务端保存的原件摘要。浏览器未授权时仍允许手动复制。 */
async function copyDigest() {
  try {
    await navigator.clipboard.writeText(props.file.sha256)
    ElMessage.success('已复制文件摘要')
  } catch {
    ElMessage.warning('无法访问剪贴板，请选中摘要手动复制')
  }
}

/** 下载当前选中的原件，不在 URL 中携带令牌。 */
async function download() {
  const file = props.file
  downloading.value = true
  try {
    const blob = source ?? await readFile(props.projectId, file)
    const link = document.createElement('a')
    link.href = URL.createObjectURL(blob)
    link.download = file.original_name
    link.click()
    setTimeout(() => URL.revokeObjectURL(link.href), 30000)
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    downloading.value = false
  }
}
</script>

<template>
  <div class="file-heading">
    <div class="file-summary">
      <button class="inspect-file" aria-label="查看原件信息" :title="file.original_name + ' · 查看原件信息'" @click="inspecting = true">
        <strong>{{ file.original_name }}</strong><ElIcon><InfoFilled /></ElIcon>
      </button>
      <small>{{ categories[file.category] }} · {{ fileSize(file.size_bytes) }} · {{ file.created_by }} · {{ projectTime(file.created_at) }}</small>
    </div>
    <div class="file-tools">
      <ElButton :icon="Download" title="下载原件" aria-label="下载原件" :loading="downloading" @click="download">下载原件</ElButton>
      <ElButton :icon="ChatLineSquare" title="关联留言" aria-label="关联留言" @click="emit('locate')">关联留言</ElButton>
      <ElButton v-if="writable" :icon="Link" @click="emit('quote')">引用到对话</ElButton>
    </div>
    <button class="tool" aria-label="关闭预览" title="关闭预览" @click="emit('close')"><ElIcon><Close /></ElIcon></button>
  </div>
  <ElDialog v-model="inspecting" title="原件信息" width="min(480px, 94vw)" class="project-dialog" align-center>
    <strong>{{ file.original_name }}</strong>
    <p>{{ categories[file.category] }} · {{ fileSize(file.size_bytes) }} · {{ file.created_by }} · {{ projectTime(file.created_at) }}</p>
    <p>SHA-256</p>
    <code class="file-digest">{{ file.sha256 }}</code>
    <div class="dialog-actions">
      <ElButton @click="copyDigest">复制校验摘要</ElButton>
      <ElButton type="primary" :loading="downloading" @click="download">下载原件</ElButton>
    </div>
  </ElDialog>
  <CadPreview v-if="/\.dwg$/i.test(file.original_name)" :key="file.id" :project-id="projectId" :file-id="file.id" />
  <div v-else class="preview-area">
    <p v-if="pending">正在加载预览…</p>
    <p v-else-if="error" role="alert">{{ error }}</p>
    <img v-else-if="image" :src="image" :alt="file.original_name" @error="error = '图片无法预览，请下载原件查看'" />
    <pre v-else-if="kind === 'text/plain'">{{ text }}</pre>
    <div v-else class="board-intro">
      <ElIcon><Document /></ElIcon>
      <strong>原件已保存</strong>
      <p>此文件暂不支持在线预览，可下载原件查看。</p>
    </div>
  </div>
</template>
