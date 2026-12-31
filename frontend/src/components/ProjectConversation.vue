<script setup lang="ts">
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ElButton, ElIcon, ElMessage } from 'element-plus'
import { ChatDotRound, Close, Paperclip, Refresh, Top } from '@element-plus/icons-vue'
import { useAuth } from '../stores/auth'
import { getHistory, sendMessage } from '../api/workspace'
import { errorMessage } from '../api'
import { projectTime } from '../utils/project'
import type { Message, ProjectFile } from '../types/workspace'
import type { PendingQuestion } from '../types/project'

const props = defineProps<{ projectId: string; completed: boolean; editable: boolean; visible: boolean; questions: PendingQuestion[] }>()
const emit = defineEmits<{ select: [file: ProjectFile]; upload: [question?: PendingQuestion]; activity: [] }>()
const auth = useAuth()
const messages = ref<Message[]>([])
const attachments = ref<ProjectFile[]>([])
const fileFilter = ref<ProjectFile>()
const content = ref('')
const error = ref('')
const sending = ref(false)
const loading = ref(false)
const hasMore = ref(false)
const log = ref<HTMLElement>()
const input = ref<HTMLTextAreaElement>()
let reader: AbortController | undefined
let requestId = ''

// 仅在改变草稿内容后生成新编号，网络失败重试时继续使用原编号。
watch([content, attachments], () => { requestId = '' })
onMounted(() => load())
onBeforeUnmount(() => reader?.abort())

// 隐藏面板初次加载时无法计算滚动高度，显示后再定位最近的留言。
watch(() => props.visible, visible => {
  if (visible && log.value) log.value.scrollTop = log.value.scrollHeight
}, { flush: 'post' })

/** 首次打开滚到最新消息，向前翻页时保持阅读位置不变。 */
async function load(older = false) {
  reader?.abort()
  reader = new AbortController()
  const { signal } = reader
  loading.value = true
  error.value = ''
  if (!older) messages.value = []
  try {
    const batch = await getHistory(props.projectId, signal, older ? messages.value[0]?.id : undefined, fileFilter.value?.id)
    if (signal.aborted) return
    const previousHeight = log.value?.scrollHeight ?? 0
    hasMore.value = batch.has_more
    messages.value = older ? [...batch.items, ...messages.value] : batch.items
    await nextTick()
    const target = log.value
    if (target && !signal.aborted) {
      target.scrollTop = older ? target.scrollTop + target.scrollHeight - previousHeight : target.scrollHeight
    }
  } catch (cause) {
    if (!signal.aborted) error.value = errorMessage(cause)
  } finally {
    if (!signal.aborted) loading.value = false
  }
}

/** 在全部历史和某一附件的引用记录之间切换。 */
function locate(file?: ProjectFile) {
  fileFilter.value = file
  void load()
}

/** 把已有原件加入待发送列表，按文件编号去重。 */
function quote(file: ProjectFile) {
  if (sending.value) return
  if (fileFilter.value) locate()
  if (!attachments.value.some(item => item.id === file.id)) {
    if (attachments.value.length >= 20) return ElMessage.warning('一条留言最多引用 20 个文件')
    attachments.value = [...attachments.value, file]
  }
  void nextTick(() => input.value?.focus())
}

defineExpose({ quote, locate, citeQuestion })

/** 将问题作为普通留言的引用，保留已有草稿且不改变服务端的问题状态。 */
function citeQuestion(question: PendingQuestion) {
  if (sending.value) return
  const quote = '「' + question.prompt + '」\n'
  if (!content.value.includes(quote)) {
    const draft = quote + content.value
    if (draft.length > 10000) return ElMessage.warning('引用后超过留言长度上限，请先精简草稿')
    content.value = draft
  }
  if (fileFilter.value) locate()
  void nextTick(() => input.value?.focus())
}

/** 保存项目留言，确认服务端写入后再清空草稿并读取最新对话。 */
async function send() {
  if (sending.value || (!content.value.trim() && !attachments.value.length)) return
  sending.value = true
  requestId ||= Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('')
  try {
    await sendMessage(props.projectId, {
      client_request_id: requestId,
      content: content.value.trim(),
      file_ids: attachments.value.map(item => item.id),
    })
    content.value = ''
    attachments.value = []
    emit('activity')
    locate()
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    sending.value = false
  }
}
</script>

<template>
  <div class="pane-title">
    <h2><ElIcon><ChatDotRound /></ElIcon>项目对话 <span v-if="questions.length" class="badge">{{ questions.length }} 待回复</span></h2>
    <button class="tool" title="刷新对话" aria-label="刷新对话" :disabled="loading" @click="load()">
      <ElIcon><Refresh /></ElIcon>
    </button>
  </div>
  <details v-if="questions.length && !fileFilter" id="questions" class="pending-cards"
    :class="{ 'no-messages': !messages.length && !error && !loading }" open>
    <summary>待确认事项</summary>
    <article v-for="(question, index) in questions" :key="question.id" :class="{ blocking: question.is_blocking }">
      <header><b>{{ index + 1 }}</b>{{ question.is_blocking ? '阻止后续设计' : '待补充说明' }}</header>
      <p>{{ question.prompt }}</p>
      <div v-if="editable && !completed">
        <button :disabled="sending" @click="citeQuestion(question)">引用到留言</button>
        <button :disabled="sending" @click="emit('upload', question)">添加补充资料</button>
      </div>
    </article>
  </details>
  <div v-if="fileFilter" class="file-filter">
    <span :title="fileFilter.original_name">关联留言 · {{ fileFilter.original_name }}</span>
    <button class="text-action" @click="locate()">全部对话</button>
  </div>
  <div ref="log" class="conversation-log" aria-label="项目留言记录">
    <p v-if="error" role="alert">{{ error }} <button class="text-action" @click="load(!!messages.length)">重试</button></p>
    <p v-else-if="loading" class="load-note">正在读取对话…</p>
    <button v-else-if="hasMore" class="text-action earlier" @click="load(true)">加载更早的留言</button>
    <div v-else-if="!messages.length && (!questions.length || fileFilter)" class="chat-empty">
      <ElIcon><ChatDotRound /></ElIcon>
      <strong>{{ fileFilter ? '该文件尚未关联留言' : '还没有项目留言' }}</strong>
      <p v-if="!fileFilter && editable && !completed">记录设计需求、变更和补充说明</p>
    </div>
    <article v-for="message in messages" :key="message.id" :class="{ mine: message.sender_id === auth.user?.id }">
      <small>{{ message.created_by || message.sender_role }} · {{ projectTime(message.created_at) }}</small>
      <div class="bubble">
        <div v-if="message.content">{{ message.content }}</div>
        <button v-for="file in message.files" :key="file.id" class="attachment-link"
          :title="file.original_name" @click="emit('select', file)">
          <ElIcon><Paperclip /></ElIcon>{{ file.original_name }}
        </button>
      </div>
    </article>
  </div>
  <p v-if="!editable || completed" class="read-note">{{ !editable ? '只读权限，可查看项目对话' : '重新打开项目后可以继续留言' }}</p>
  <form v-else class="composer" @submit.prevent="send">
    <div v-if="attachments.length" class="draft-files">
      <button v-for="file in attachments" :key="file.id" type="button" class="attachment-link"
        :disabled="sending" :aria-label="'取消引用 ' + file.original_name"
        @click="attachments = attachments.filter(item => item.id !== file.id)">
        <span>{{ file.original_name }}</span><ElIcon><Close /></ElIcon>
      </button>
    </div>
    <textarea ref="input" v-model="content" aria-label="项目留言" placeholder="输入设计需求或补充说明…" rows="3"
      maxlength="10000" :disabled="sending" @keydown.ctrl.enter.prevent="send" @keydown.meta.enter.prevent="send" />
    <div class="composer-tools">
      <button type="button" class="tool" aria-label="添加附件" title="添加附件" :disabled="sending" @click="emit('upload')">
        <ElIcon><Paperclip /></ElIcon>
      </button>
      <small>Ctrl + Enter</small>
      <ElButton type="primary" native-type="submit" :icon="Top" :loading="sending"
        :disabled="!content.trim() && !attachments.length">发送</ElButton>
    </div>
  </form>
</template>
