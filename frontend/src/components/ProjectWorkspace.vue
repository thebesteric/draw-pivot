<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElButton, ElIcon, ElPagination } from 'element-plus'
import { ArrowLeft, ArrowRight, ChatDotRound, Document, FolderOpened, Picture, Plus, Upload } from '@element-plus/icons-vue'
import { listFiles } from '../api/workspace'
import { useQuery } from '../composables/useQuery'
import { fileSize } from '../utils/files'
import { projectTime } from '../utils/project'
import { categories, type Category, type ProjectFile } from '../types/workspace'
import type { PendingQuestion, ProjectDetail } from '../types/project'
import FilePreview from './FilePreview.vue'
import ProjectConversation from './ProjectConversation.vue'
import UploadDialog from './UploadDialog.vue'

const props = defineProps<{ project: ProjectDetail }>()
const projectId = props.project.id
const emit = defineEmits<{ activity: [] }>()
const page = ref(1)
const writable = computed(() => props.project.can_edit && !props.project.is_completed)
const { data, loading, error, reload } = useQuery(signal => listFiles(projectId, page.value, signal))
const selected = ref<ProjectFile>()
const upload = ref<{ category: Category; attach: boolean; question?: PendingQuestion }>()
const chat = ref<InstanceType<typeof ProjectConversation>>()
const panels = ['项目资料', '文件预览', '项目对话']
// 从图册待办进入时，窄屏直接显示待回复问题，普通入口仍优先显示资料列表。
const panel = ref(useRoute().hash === '#questions' && props.project.open_question_count ? 2 : 0)
const filesCollapsed = ref(false)
const chatCollapsed = ref(false)
const drawings = computed(() => data.value?.items.filter(file => /\.dwg$/i.test(file.original_name)) ?? [])
const materialCounts = computed(() => {
  if (props.project.material_counts) return props.project.material_counts
  // 旧版服务不提供汇总。仅在当前页包含全部资料时才推断缺项。
  const files = data.value
  if (!files || files.total !== files.items.length) return
  const counts: Record<string, number> = {}
  for (const file of files.items) counts[file.category] = (counts[file.category] ?? 0) + 1
  return counts
})
// 优先展示当前页的主图，其次展示首份资料，用户主动打开后才触发读取或 DWG 解析。
const featuredFile = computed(() => {
  const files = data.value?.items
  return files?.find(file => file.category === 'main_dwg') ?? files?.[0]
})

/** 关闭文件后展开资料区，让用户直接选择下一份原件。 */
function closePreview() {
  selected.value = undefined
  filesCollapsed.value = false
  panel.value = 0
}

/** 左侧列表与消息附件共用同一个文件预览区。 */
function select(file: ProjectFile) {
  selected.value = file
  panel.value = 1
}

/** 新文件始终在第一页显示，上传到对话时同时加入草稿。 */
function uploaded(file: ProjectFile) {
  const { attach, question } = upload.value ?? {}
  upload.value = undefined
  if (page.value === 1) reload()
  else page.value = 1
  select(file)
  if (attach) {
    // 补件成功后再引用对应问题，取消上传时不改动原草稿。
    if (question) chat.value?.citeQuestion(question)
    quote(file)
  }
  emit('activity')
}

/** 在窄屏切换到对话面板后再聚焦输入区域。 */
function quote(file: ProjectFile) {
  chatCollapsed.value = false
  panel.value = 2
  void nextTick(() => chat.value?.quote(file))
}

/** 显示当前文件曾经关联的留言。 */
function locate(file: ProjectFile) {
  chatCollapsed.value = false
  panel.value = 2
  chat.value?.locate(file)
}
</script>

<template>
  <div class="workspace-tabs" role="group" aria-label="工作台面板">
    <button v-for="(label, index) in panels" :key="label" :aria-pressed="panel === index" @click="panel = index">{{ label }}</button>
  </div>
  <div class="surface workbench" :class="{ 'fold-files': filesCollapsed, 'fold-chat': chatCollapsed }">
    <section class="work-pane file-pane" :class="{ active: panel === 0 }" aria-label="项目资料">
      <button class="pane-toggle" :aria-expanded="!filesCollapsed"
        :aria-label="filesCollapsed ? '展开项目资料' : '收起项目资料'" :title="filesCollapsed ? '展开项目资料' : '收起项目资料'"
        @click="filesCollapsed = !filesCollapsed">
        <ElIcon><ArrowRight v-if="filesCollapsed" /><ArrowLeft v-else /></ElIcon>
        <template v-if="filesCollapsed"><ElIcon><FolderOpened /></ElIcon>资料</template>
      </button>
      <div class="pane-title">
        <h2><ElIcon><FolderOpened /></ElIcon>项目资料</h2>
        <button v-if="writable" class="tool" aria-label="上传资料" title="上传资料"
          @click="upload = { category: materialCounts?.main_dwg ? 'supplement' : 'main_dwg', attach: false }">
          <ElIcon><Plus /></ElIcon>
        </button>
      </div>
      <details v-if="materialCounts" class="material-check" open>
        <summary>资料清单</summary>
        <div v-for="(label, category) in categories" :key="category" class="material-row">
          <span>{{ category === 'main_dwg' ? '主图 DWG' : label }}</span>
          <span v-if="materialCounts[category]" class="received">{{ materialCounts[category] }} 份已上传</span>
          <span v-else :class="{ missing: category === 'main_dwg' }">{{ category === 'main_dwg' ? '待上传' : '可选' }}</span>
          <button v-if="writable" :aria-label="'添加' + label" :title="'添加' + label"
            @click="upload = { category, attach: false }"><ElIcon><Plus /></ElIcon></button>
        </div>
      </details>
      <div class="directory-title">原件目录 <span>{{ data?.total ?? 0 }}</span></div>
      <p v-if="error" role="alert" class="load-note">{{ error }} <button class="text-action" @click="reload">重试</button></p>
      <p v-else-if="loading" class="load-note">正在读取资料…</p>
      <div v-else-if="!data?.total" class="files-empty">
        <p>暂无项目资料</p>
        <ElButton v-if="writable" class="mobile-upload" :icon="Upload"
          @click="upload = { category: 'main_dwg', attach: false }">上传主图</ElButton>
      </div>
      <template v-else>
        <div class="file-list">
          <button v-for="file in data.items" :key="file.id" :aria-pressed="selected?.id === file.id"
            :title="file.original_name + ' · ' + file.id" @click="select(file)">
            <ElIcon><Picture v-if="file.category === 'render'" /><Document v-else /></ElIcon>
            <span><strong>{{ file.original_name }}</strong>
              <small>{{ categories[file.category] }} · {{ fileSize(file.size_bytes) }} · {{ projectTime(file.created_at).slice(5) }}</small>
            </span>
          </button>
        </div>
        <ElPagination v-if="data.total > data.page_size" v-model:current-page="page" layout="prev, pager, next"
          size="small" :total="data.total" :page-size="data.page_size" :pager-count="5" />
      </template>
    </section>
    <section class="work-pane preview-pane" :class="{ active: panel === 1 }" aria-label="文件预览">
      <div v-if="selected && drawings.length > 1 && drawings.some(file => file.id === selected?.id)"
        class="drawing-switch" role="group" aria-label="切换本页图纸">
        <span>图纸</span>
        <button v-for="(file, index) in drawings" :key="file.id" :aria-pressed="file.id === selected.id"
          :title="file.original_name + ' · ' + projectTime(file.created_at)" @click="select(file)">
          {{ String(index + 1).padStart(2, '0') }} · {{ file.original_name }}
        </button>
      </div>
      <FilePreview v-if="selected" :project-id="project.id" :file="selected" :writable="writable"
        @locate="locate(selected)" @quote="quote(selected)" @close="closePreview" />
      <div v-else class="preview-area preview-empty">
        <div class="board-intro">
          <img src="../assets/empty-project.svg" alt="" width="218" />
          <strong>{{ featuredFile?.original_name || '项目图纸' }}</strong>
          <ElButton v-if="featuredFile" type="primary" @click="select(featuredFile)">
            {{ featuredFile.category === 'main_dwg' ? '预览主图' : '查看资料' }}
          </ElButton>
          <ElButton v-else-if="writable && data?.total === 0" type="primary" :icon="Upload"
            @click="upload = { category: 'main_dwg', attach: false }">上传主图</ElButton>
          <p v-if="!data?.total && !loading && !error">{{ writable ? '支持 DWG 格式，文档和效果图可后续补充。' : '暂无可预览的资料。' }}</p>
        </div>
      </div>
    </section>
    <section class="work-pane chat-pane" :class="{ active: panel === 2 }" aria-label="项目对话">
      <button class="pane-toggle" :aria-expanded="!chatCollapsed"
        :aria-label="chatCollapsed ? '展开项目对话' : '收起项目对话'" :title="chatCollapsed ? '展开项目对话' : '收起项目对话'"
        @click="chatCollapsed = !chatCollapsed">
        <ElIcon><ArrowLeft v-if="chatCollapsed" /><ArrowRight v-else /></ElIcon>
        <template v-if="chatCollapsed"><ElIcon><ChatDotRound /></ElIcon>对话</template>
      </button>
      <!-- 仅隐藏内容，收起再展开时保留对话草稿、附件和当前文件的预览状态。 -->
      <ProjectConversation ref="chat" :project-id="project.id" :questions="project.open_questions"
        :editable="project.can_edit" :completed="project.is_completed" :visible="panel === 2 && !chatCollapsed"
        @select="select" @activity="emit('activity')" @upload="upload = { category: 'supplement', attach: true, question: $event }" />
    </section>
  </div>
  <UploadDialog v-if="upload && writable" :project-id="project.id" :category="upload.category" :attach="upload.attach"
    @close="upload = undefined" @saved="uploaded" />
</template>
