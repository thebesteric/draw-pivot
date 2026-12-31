<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { useRoute } from 'vue-router'
import { ElButton, ElIcon } from 'element-plus'
import { ChatDotRound, CircleCheck, Close, EditPen, RefreshLeft, Document } from '@element-plus/icons-vue'
import { getProject } from '../api/projects'
import { useQuery } from '../composables/useQuery'
import type { ProjectAction, ProjectDetail } from '../types/project'
import { projectTime, stageLabel } from '../utils/project'
import ProjectStatus from '../components/ProjectStatus.vue'
import ProjectProgress from '../components/ProjectProgress.vue'
import ProjectDialog from '../components/ProjectDialog.vue'
import ProjectHistory from '../components/ProjectHistory.vue'
import ProjectWorkspace from '../components/ProjectWorkspace.vue'

const route = useRoute()
// 布局按路径重新挂载页面，将所有操作固定到进入页面时的项目。
const id = String(route.params.projectId)
const { data: project, loading, error, reload } = useQuery(signal => getProject(id, signal))
const action = ref<ProjectAction>()
const overview = ref<HTMLDialogElement>()
const blocking = computed(() => project.value?.open_questions.filter(question => question.is_blocking).length ?? 0)
let refresh: AbortController | undefined
onBeforeUnmount(() => refresh?.abort())

/** 添加资料或留言后静默更新项目摘要，保留当前选中的文件和输入草稿。 */
async function syncActivity() {
  refresh?.abort()
  const controller = new AbortController()
  refresh = controller
  try {
    const latest = await getProject(id, controller.signal)
    if (!controller.signal.aborted && project.value && latest.version >= project.value.version) {
      project.value = latest
    }
  } catch {
    if (!controller.signal.aborted) reload()
  }
}

/** 写入成功后采用服务端返回的最新版本，完成状态变化时同步刷新历史。 */
function saved(updated: ProjectDetail) {
  refresh?.abort()
  action.value = undefined
  project.value = updated
}

/** 发生并发冲突或权限变更时重新校验访问权限和项目详情。 */
function recover() {
  action.value = undefined
  reload()
}
</script>

<template>
  <div v-if="loading" class="surface placeholder" role="status">正在读取项目…</div>
  <div v-else-if="error" class="surface placeholder" role="alert">
    <h2>无法打开项目</h2><p>{{ error }}</p><ElButton @click="reload">重新加载</ElButton>
  </div>
  <template v-else-if="project">
    <Teleport to="#project-progress"><ProjectProgress :stage="project.stage" /></Teleport>
    <div class="detail-heading">
      <div class="title-block">
        <h1 :title="project.name">{{ project.name }}</h1>
        <div class="detail-meta">
          <ProjectStatus :completed="project.is_completed" />
          <span class="stage-label" :data-stage="project.stage">
            {{ stageLabel(project.stage, project.has_main_dwg) }}<template v-if="blocking"> · {{ blocking }} 项阻断</template>
          </span>
          <span>项目 V{{ project.version }}</span>
          <span v-if="!project.can_edit">只读</span>
        </div>
      </div>
      <div class="detail-actions">
        <button class="overview-trigger" aria-haspopup="dialog" @click="overview?.showModal()">
          <ElIcon><Document /></ElIcon>项目概览
        </button>
        <template v-if="project.can_edit">
          <ElButton :icon="EditPen" @click="action = { kind: 'rename', project }">重命名</ElButton>
          <ElButton type="primary" :icon="project.is_completed ? RefreshLeft : CircleCheck"
            :disabled="!project.is_completed && !!project.open_question_count"
            :title="!project.is_completed && project.open_question_count ? '仍有待回复问题，暂不能完成项目' : undefined"
            @click="action = { kind: 'toggle', project }">{{ project.is_completed ? '重新打开' : '标记完成' }}</ElButton>
        </template>
      </div>
    </div>
    <ProjectWorkspace :project="project" @activity="syncActivity" />
    <dialog ref="overview" class="project-overview" aria-label="项目概览" @click.self="overview?.close()">
      <header>
        <strong>项目概览</strong>
        <button aria-label="关闭项目概览" @click="overview?.close()"><ElIcon><Close /></ElIcon></button>
      </header>
      <section class="detail-section">
        <h2><ElIcon><ChatDotRound /></ElIcon>待回复问题 <span class="badge">{{ project.open_question_count }}</span></h2>
        <p v-if="!project.open_questions.length" class="quiet">暂无待回复问题</p>
        <ul v-else class="questions">
          <li v-for="question in project.open_questions" :key="question.id">
            <span v-if="question.is_blocking">阻止后续设计</span>{{ question.prompt }}
          </li>
        </ul>
      </section>
      <section class="detail-section">
        <h2><ElIcon><Document /></ElIcon>项目信息</h2>
        <dl class="facts">
          <div class="revision"><dt>项目名称</dt><dd>{{ project.name }}</dd></div>
          <div><dt>设计阶段</dt><dd>{{ stageLabel(project.stage, project.has_main_dwg) }}</dd></div>
          <div><dt>项目版本</dt><dd>V{{ project.version }}</dd></div>
          <div><dt>创建时间</dt><dd>{{ projectTime(project.created_at) }}</dd></div>
          <div><dt>更新时间</dt><dd>{{ projectTime(project.updated_at) }}</dd></div>
          <div class="revision"><dt>当前图纸修订</dt><dd>{{ project.active_revision_id ?? '暂无图纸修订' }}</dd></div>
        </dl>
      </section>
      <ProjectHistory :key="project.version" :id="project.id" />
    </dialog>
    <ProjectDialog v-if="action" :action="action" @close="action = undefined" @saved="saved" @stale="recover" />
  </template>
</template>
