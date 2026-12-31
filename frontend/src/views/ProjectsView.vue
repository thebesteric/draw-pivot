<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElButton, ElIcon, ElInput, ElPagination } from 'element-plus'
import { TopRight, EditPen, Plus, Search, CircleCheck, RefreshLeft, Right } from '@element-plus/icons-vue'
import { listProjects } from '../api/projects'
import { useQuery } from '../composables/useQuery'
import { projectTime, stageLabel } from '../utils/project'
import type { Project, ProjectAction, ProjectDetail } from '../types/project'
import ProjectDialog from '../components/ProjectDialog.vue'
import ProjectStatus from '../components/ProjectStatus.vue'
import ProjectProgress from '../components/ProjectProgress.vue'

const filters = [
  { label: '全部', value: 'all' },
  { label: '未完成', value: 'open' },
  { label: '已完成', value: 'done' },
]
const phases = [
  { label: '待补充', value: 'waiting_input' },
  { label: '待审阅', value: 'reviewing' },
  { label: '已定稿', value: 'finalized' },
]
const route = useRoute()
const router = useRouter()
const action = ref<ProjectAction>()
const pageSize = 10
const covers = Object.values(import.meta.glob<string>('../assets/covers/*.webp', {
  eager: true, import: 'default',
}))

/** 用 UUID 的不同位选择插画、取景和色调，避免同一幅插画在图册里频繁重复。 */
function coverFor(id: string) {
  const seed = Number.parseInt(id.slice(-8), 16) || 0
  // 仅依赖稳定的项目编号，翻页、筛选及重命名时保留原有构图。
  return {
    src: covers[seed % covers.length],
    style: {
      '--direction': seed & 0x100 ? -1 : 1,
      '--crop': 1 + ((seed >> 10) & 3) * 0.06,
      '--offset': seed & 0x1000 ? '35%' : '-35%',
      filter: ['none', 'sepia(.25)', 'saturate(.55)', 'hue-rotate(-12deg)'][(seed >> 15) & 3],
    },
  }
}

const status = computed(() => filters.find(item => item.value === route.query.status)?.value ?? 'all')
const stage = computed(() => phases.find(item => item.value === route.query.stage)?.value)
const search = computed(() => typeof route.query.q === 'string' ? route.query.q.slice(0, 200) : '')
const page = computed(() => {
  const value = Number(route.query.page)
  return Number.isInteger(value) && value > 0 && value <= 2147483647 ? value : 1
})
const text = ref(search.value)
const filtered = computed(() => status.value !== 'all' || !!search.value || !!stage.value)
const { data, loading, error, reload } = useQuery(signal => listProjects({
  q: search.value || undefined,
  stage: stage.value,
  is_completed: status.value === 'all' ? undefined : status.value === 'done',
  page: page.value, page_size: pageSize,
}, signal))

/** 每个筛选维度都显示应用另一维度后的跨页数量，便于切换。 */
function countFor(state: string, phase?: string) {
  return data.value?.groups?.reduce((total, group) => {
    if (phase && group.stage !== phase) return total
    if (state !== 'all' && group.is_completed !== (state === 'done')) return total
    return total + group.count
  }, 0)
}

/** 待回复优先于一般阶段提示，避免将普通问题误称为阻断。 */
function notice(project: Project) {
  if (project.open_question_count) return project.open_question_count + ' 项待回复'
  return phases.find(item => item.value === project.stage)?.label
}

// 查询参数保存在路由中，从项目详情返回或刷新页面时恢复筛选和页码。
let timer: ReturnType<typeof setTimeout> | undefined
onBeforeUnmount(() => clearTimeout(timer))
watch(search, value => { text.value = value })

/** 修改筛选时回到第一页，阶段与完成状态独立写入路由。 */
function navigate(filter = status.value, targetPage = 1, keyword = text.value.trim(), phase = stage.value) {
  clearTimeout(timer)
  void router.replace({ name: 'projects', query: {
    q: keyword || undefined, status: filter === 'all' ? undefined : filter,
    stage: phase || undefined,
    page: targetPage === 1 ? undefined : String(targetPage),
  } })
}

/** 合并连续输入，按回车或清空时可以立即搜索。 */
function scheduleSearch() {
  clearTimeout(timer)
  timer = setTimeout(() => navigate(), 300)
}

// 修改完成状态后，当前筛选结果的末页可能消失。
watch(data, result => {
  if (!result) return
  const last = Math.max(1, Math.ceil(result.total / pageSize))
  if (page.value > last) navigate(status.value, last, search.value)
})

/** 创建成功进入项目详情，其余操作保持当前列表上下文。 */
function saved(project: ProjectDetail) {
  const created = action.value?.kind === 'create'
  action.value = undefined
  if (created) void router.push({ name: 'project', params: { projectId: project.id } })
  else reload()
}

/** 丢弃旧版本快照，要求用户基于最新状态再次决定是否修改。 */
function recover() {
  action.value = undefined
  reload()
}
</script>

<template>
  <div class="page-heading album-heading">
    <div><h1>我的项目</h1><p class="subtitle">按最近活动时间排序</p></div>
    <ElButton type="primary" size="large" :icon="Plus" @click="action = { kind: 'create' }">新建项目</ElButton>
  </div>
  <section class="album" aria-label="项目列表" :aria-busy="loading">
    <div v-if="data?.attention?.length" class="attention">
      <strong>待我处理</strong>
      <div>
        <RouterLink v-for="task in data.attention" :key="task.id"
          :to="{ name: 'project', params: { projectId: task.id }, query: route.query, hash: task.open_question_count ? '#questions' : '' }">
          <b>{{ task.name }}</b><span>{{ notice(task) }}</span><ElIcon><Right /></ElIcon>
        </RouterLink>
      </div>
    </div>
    <div class="toolbar">
      <div class="filters" role="group" aria-label="按完成状态筛选">
        <button v-for="item in filters" :key="item.value" :aria-pressed="status === item.value"
          @click="navigate(item.value)">
          {{ item.label }}
          <span v-if="data?.groups" aria-hidden="true">{{ countFor(item.value, stage) }}</span>
        </button>
      </div>
      <div v-if="data?.groups || loading" class="phase-filters" role="group" aria-label="按设计阶段筛选">
        <button v-for="phase in phases" :key="phase.value" :data-stage="phase.value"
          :aria-pressed="phase.value === stage" :aria-label="phase.label"
          @click="navigate(status, 1, text.trim(), stage === phase.value ? '' : phase.value)">
          {{ phase.label }} · {{ countFor(status, phase.value) ?? '–' }}
        </button>
      </div>
      <ElInput v-model="text" class="search" clearable maxlength="200" :prefix-icon="Search"
        aria-label="搜索项目名称" placeholder="搜索项目名称" @input="scheduleSearch"
        @clear="navigate()" @keyup.enter="navigate()" />
    </div>

    <div v-if="loading" class="placeholder" role="status">正在加载项目…</div>
    <div v-else-if="error" class="placeholder" role="alert">
      <h2>无法加载项目</h2><p>{{ error }}</p><ElButton @click="reload">重新加载</ElButton>
    </div>
    <div v-else-if="!data?.total" class="placeholder">
      <img src="../assets/empty-project.svg" alt="" width="260" height="168" />
      <h2>{{ filtered ? '没有符合条件的项目' : '还没有项目' }}</h2>
      <p>{{ filtered ? '试试其他名称，或清除当前筛选条件。' : '新建一个项目，开始管理你的设计资料与图纸。' }}</p>
      <ElButton v-if="filtered" @click="text = ''; navigate('all', 1, '', '')">清除筛选</ElButton>
      <ElButton v-else plain type="primary" :icon="Plus" @click="action = { kind: 'create' }">新建第一个项目</ElButton>
    </div>
    <template v-else>
      <ul class="project-list">
        <li v-for="(project, index) in data.items" :key="project.id" class="project-row">
          <RouterLink class="project-name" :title="project.name"
            :aria-label="project.open_question_count ? project.name + '，' + notice(project) : undefined"
            :to="{ name: 'project', params: { projectId: project.id }, query: route.query }">
            <span class="project-cover" aria-hidden="true">
              <img v-bind="coverFor(project.id)" alt="" width="960" height="540" :loading="index < 3 ? 'eager' : 'lazy'" />
              <span>{{ String((page - 1) * pageSize + index + 1).padStart(2, '0') }}</span>
              <b v-if="notice(project)" class="cover-note" :data-stage="project.open_question_count ? 'waiting_input' : project.stage">
                {{ notice(project) }}
              </b>
            </span>
            <ProjectProgress compact :stage="project.stage" />
            <span class="project-title"><strong>{{ project.name }}</strong><ElIcon><TopRight /></ElIcon></span>
          </RouterLink>
          <div class="project-meta">
            <ProjectStatus :completed="project.is_completed" />
            <span>{{ stageLabel(project.stage, project.has_main_dwg) }}</span>
            <span>V{{ project.version }}</span>
          </div>
          <div class="project-foot">
            <time :datetime="project.last_activity_at">{{ projectTime(project.last_activity_at) }} 更新</time>
            <div v-if="project.can_edit" class="row-actions">
              <button title="重命名" :aria-label="'重命名 ' + project.name"
                @click="action = { kind: 'rename', project }"><ElIcon><EditPen /></ElIcon></button>
              <button :title="project.is_completed ? '重新打开' : project.open_question_count ? '仍有待回复问题，暂不能完成项目' : '标记完成'"
                :disabled="!project.is_completed && !!project.open_question_count"
                :aria-label="project.is_completed ? '重新打开' : '标记完成'"
                @click="action = { kind: 'toggle', project }">
                <ElIcon><RefreshLeft v-if="project.is_completed" /><CircleCheck v-else /></ElIcon>
              </button>
            </div>
            <span v-else class="readonly">只读</span>
          </div>
        </li>
      </ul>
      <footer class="list-footer">
        <span>共 {{ data.total }} 个项目 · 按最近活动时间排序</span>
        <ElPagination v-if="data.total > pageSize" :current-page="page" :page-size="pageSize" layout="prev, pager, next"
          :pager-count="5" :total="data.total" @current-change="navigate(status, $event, search)" />
      </footer>
    </template>
  </section>
  <ProjectDialog v-if="action" :action="action" @close="action = undefined" @saved="saved" @stale="recover" />
</template>
