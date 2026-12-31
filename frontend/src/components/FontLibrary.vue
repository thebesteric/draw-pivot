<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElButton, ElDialog, ElIcon, ElInput, ElMessage, ElTable, ElTableColumn, ElTooltip, type TableInstance } from 'element-plus'
import { Search, CircleCheck, VideoPlay, VideoPause, Delete, CopyDocument } from '@element-plus/icons-vue'
import {
  batchFonts,
  listFonts,
  removeFont,
  setFont,
  uploadFonts,
  type CadFont,
  type FontBatchAction,
} from '../api/fonts'
import { errorMessage } from '../api'
import { useQuery } from '../composables/useQuery'

const { personal = false, projectId, writable = true } = defineProps<{
  personal?: boolean
  projectId?: string
  writable?: boolean
}>()

const system = ref(false)
const scope = computed(() => (projectId ? 'PROJECT' : personal && !system.value ? 'USER' : 'SYSTEM'))
const isSystemAdmin = computed(() => !projectId && !personal)
const { data, error, loading, reload } = useQuery(signal => listFonts(signal, personal, projectId))
const readOnly = computed(() => !writable || (personal && system.value))
const entries = computed(() => data.value?.items.filter(item => item.scope_type === scope.value) ?? [])

const busy = ref(false)
const confirmed = ref(false)
const query = ref('')
const licenseFilter = ref<'all' | 'unconfirmed' | 'confirmed'>('all')
const enableFilter = ref<'all' | 'enabled' | 'disabled'>('all')
const typeFilter = ref('all')
const input = ref<HTMLInputElement>()
const tableRef = ref<TableInstance>()
const selected = ref<CadFont[]>([])
const results = ref<string[]>([])

interface ConfirmState {
  action: FontBatchAction
  targets: CadFont[]
  isBatch: boolean
}
const confirmDialog = ref<ConfirmState | null>(null)
const dialogLicenseChecked = ref(false)
const dialogAlsoEnable = ref(true)

const pendingLicenseCount = computed(() => entries.value.filter(f => !f.license_confirmed).length)
const fontTypes = computed(() => Array.from(new Set(entries.value.map(f => f.font_type))).sort())

const visible = computed(() => {
  const q = query.value.trim().toLowerCase()
  return entries.value.filter((item) => {
    if (licenseFilter.value === 'unconfirmed' && item.license_confirmed) return false
    if (licenseFilter.value === 'confirmed' && !item.license_confirmed) return false
    if (enableFilter.value === 'enabled' && !item.is_enabled) return false
    if (enableFilter.value === 'disabled' && item.is_enabled) return false
    if (typeFilter.value !== 'all' && item.font_type !== typeFilter.value) return false
    if (!q) return true
    return [item.file_name, item.font_type, item.sha256].join(' ').toLowerCase().includes(q)
  })
})

const selectedUnconfirmedCount = computed(() => selected.value.filter(item => !item.license_confirmed).length)

watch([scope, query, licenseFilter, enableFilter, typeFilter], () => {
  clearSelection()
})

function clearSelection() {
  selected.value = []
  tableRef.value?.clearSelection()
}

function onSelectionChange(rows: CadFont[]) {
  selected.value = rows
}

function formatSize(bytes: number) {
  return bytes >= 1048576 ? `${(bytes / 1048576).toFixed(2)} MiB` : `${(bytes / 1024).toFixed(1)} KiB`
}

async function copySha(sha: string) {
  try {
    await navigator.clipboard.writeText(sha)
    ElMessage.success('已复制完整 SHA-256')
  } catch {
    ElMessage.info(sha)
  }
}

/** 批量选择后按顺序校验，某个字体失败时仍继续其他文件。 */
async function register() {
  const files = Array.from(input.value?.files ?? [])
  if (readOnly.value || !confirmed.value || busy.value || !files.length) return
  busy.value = true
  results.value = []
  try {
    const batch = await uploadFonts(files, personal, confirmed.value, projectId)
    results.value = batch.messages
    if (batch.added) reload()
  } finally {
    busy.value = false
    if (input.value) input.value.value = ''
  }
}

/** 打开统一确认弹窗，按操作类型配置授权勾选框与“同时启用”选项。 */
function openActionDialog(action: FontBatchAction, targets: CadFont[], isBatch: boolean) {
  if (busy.value || readOnly.value || !targets.length) return
  dialogLicenseChecked.value = false
  dialogAlsoEnable.value = true
  confirmDialog.value = { action, targets, isBatch }
}

const dialogNeedsLicenseCheck = computed(() => {
  const state = confirmDialog.value
  if (!state) return false
  if (state.action === 'confirm_license') return true
  if (state.action === 'enable') return state.targets.some(item => !item.license_confirmed)
  return false
})

const dialogTitle = computed(() => {
  const state = confirmDialog.value
  if (!state) return ''
  const prefix = state.isBatch ? '批量' : ''
  const count = state.isBatch ? `（${state.targets.length} 项）` : ''
  if (state.action === 'confirm_license') return `${prefix}确认字体授权${count}`
  if (state.action === 'enable') return `${prefix}启用字体${count}`
  if (state.action === 'disable') return `${prefix}停用字体${count}`
  return `${prefix}移除字体${count}`
})

/** 单行启停：无需额外确认的场景直接提交，需授权或系统停用时弹出确认框。 */
async function handleSingleToggle(item: CadFont) {
  if (busy.value || readOnly.value) return
  const nextEnabled = !item.is_enabled
  if (nextEnabled && !item.license_confirmed) {
    openActionDialog('confirm_license', [item], false)
    return
  }
  if (isSystemAdmin.value && !nextEnabled) {
    openActionDialog('disable', [item], false)
    return
  }
  busy.value = true
  try {
    const changed = await setFont(item, nextEnabled, personal, projectId)
    Object.assign(item, changed)
    results.value = [item.file_name + (nextEnabled ? ' 已启用' : ' 已停用')]
    reload()
  } catch (cause) {
    results.value = [errorMessage(cause)]
  } finally {
    busy.value = false
  }
}

/** 提交确认弹窗中的单项或批量字体操作，并汇总展示成功和失败明细。 */
async function executeConfirmAction() {
  const state = confirmDialog.value
  if (!state || busy.value) return
  if (dialogNeedsLicenseCheck.value && !dialogLicenseChecked.value) return

  busy.value = true
  results.value = []
  try {
    if (!state.isBatch && state.targets.length === 1 && state.action === 'delete') {
      const target = state.targets[0]!
      await removeFont(target, projectId)
      results.value = [target.file_name + ' 已移除']
    } else if (!state.isBatch && state.targets.length === 1 && state.action !== 'confirm_license') {
      const target = state.targets[0]!
      const nextEnabled = state.action === 'enable'
      const changed = await setFont(target, nextEnabled, personal, projectId)
      Object.assign(target, changed)
      results.value = [target.file_name + (nextEnabled ? ' 已启用' : ' 已停用')]
    } else {
      const ids = state.targets.map(item => item.id)
      const outcome = await batchFonts(
        ids,
        state.action,
        {
          licenseConfirmed: dialogLicenseChecked.value || !dialogNeedsLicenseCheck.value,
          alsoEnable: dialogAlsoEnable.value,
        },
        personal,
        projectId,
      )
      const okCount = state.action === 'delete' ? outcome.deleted_ids.length : outcome.succeeded.length
      const verb = state.action === 'confirm_license'
        ? (dialogAlsoEnable.value ? '完成授权确认并启用' : '完成授权确认')
        : state.action === 'enable'
          ? '已启用'
          : state.action === 'disable'
            ? '已停用'
            : '已移除'
      const lines = [`处理完成：${okCount} 项${verb}${outcome.failed.length ? `，${outcome.failed.length} 项失败` : ''}`]
      for (const fail of outcome.failed) {
        lines.push(`${fail.file_name || fail.id} · ${fail.message}`)
      }
      results.value = lines
      if (okCount > 0) ElMessage.success(`${okCount} 项字体${verb}`)
    }
    confirmDialog.value = null
    clearSelection()
    reload()
  } catch (cause) {
    results.value = [errorMessage(cause)]
    ElMessage.error(errorMessage(cause))
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="font-library" :aria-busy="busy || loading">
    <div class="header-row">
      <div>
        <h2 v-if="!projectId">{{ personal ? '我的字体库' : '系统字体库' }}</h2>
        <p class="desc">
          {{ projectId
            ? '项目成员共享，同名时优先使用项目字体'
            : personal
              ? '个人字体仅自己可见，优先于同名系统字体'
              : '所有项目共享 · 配置目录新字体会在启动时自动登记为「授权待确认」' }}
          · SHX、TTF、TTC、OTF · 单个文件最多 32 MiB
        </p>
        <p v-if="(personal || projectId) && data" class="capacity">
          <progress :value="data.used_bytes" :max="data.quota_bytes" :aria-label="projectId ? '项目字体容量' : '个人字体容量'" />
          <span class="tabular">已用 {{ (data.used_bytes / 1048576).toFixed(2) }} / {{ data.quota_bytes / 1048576 }} MiB</span>
        </p>
      </div>
      <div class="upload-area">
        <input ref="input" type="file" multiple hidden accept=".shx,.ttf,.ttc,.otf" aria-label="选择字体文件" @change="register" />
        <ElButton v-if="!readOnly" type="primary" :disabled="busy || !confirmed" @click="input?.click()">
          {{ busy ? '处理中…' : '批量上传字体' }}
        </ElButton>
      </div>
    </div>

    <nav v-if="personal" class="scope-nav" aria-label="字体来源">
      <button v-for="item in [false, true]" :key="String(item)" type="button" :aria-pressed="system === item" :disabled="busy"
        @click="system = item; query = ''; licenseFilter = 'all'; enableFilter = 'all'; typeFilter = 'all'; results = []">
        {{ item ? '系统字体（只读）' : '个人字体' }}
      </button>
    </nav>

    <label v-if="!readOnly" class="confirm">
      <input v-model="confirmed" type="checkbox" :disabled="busy" />
      <span>{{ projectId ? '我确认有权将所选字体共享给本项目成员用于图纸预览' : '我确认有权在项目预览中使用所上传的字体' }}</span>
    </label>

    <div v-if="results.length" class="feedback" role="status">
      <div class="feedback-lines">
        <div v-for="(message, i) in results" :key="i">{{ message }}</div>
      </div>
      <button type="button" class="feedback-close" aria-label="关闭提示" @click="results = []">×</button>
    </div>

    <div class="filter-bar">
      <div class="filter-left">
        <ElInput v-model="query" class="font-search" clearable placeholder="模糊搜索文件名、格式或 SHA-256"
          :prefix-icon="Search" aria-label="搜索字体" />
        <div v-if="isSystemAdmin" class="chip-group" role="group" aria-label="授权状态筛选">
          <button type="button" class="chip" :aria-pressed="licenseFilter === 'all'"
            @click="licenseFilter = 'all'">全部 ({{ entries.length }})</button>
          <button type="button" class="chip warn" :aria-pressed="licenseFilter === 'unconfirmed'"
            @click="licenseFilter = 'unconfirmed'">待确认授权 ({{ pendingLicenseCount }})</button>
          <button type="button" class="chip" :aria-pressed="licenseFilter === 'confirmed'"
            @click="licenseFilter = 'confirmed'">已确认 ({{ entries.length - pendingLicenseCount }})</button>
        </div>
      </div>
      <div class="filter-right">
        <select v-model="typeFilter" class="field-control compact-select" aria-label="按字体格式筛选">
          <option value="all">全部格式</option>
          <option v-for="t in fontTypes" :key="t" :value="t">{{ t }}</option>
        </select>
        <select v-model="enableFilter" class="field-control compact-select" aria-label="按启停状态筛选">
          <option value="all">全部状态</option>
          <option value="enabled">仅已启用</option>
          <option value="disabled">仅已停用</option>
        </select>
      </div>
    </div>

    <!-- 多选批量操作条 -->
    <div v-if="!readOnly && selected.length" class="batch-bar" role="region" aria-label="批量字体操作">
      <div class="batch-summary tabular">
        已选择 <strong>{{ selected.length }}</strong> 项字体
        <span v-if="isSystemAdmin && selectedUnconfirmedCount" class="pending-hint">
          （其中 {{ selectedUnconfirmedCount }} 项待确认授权）
        </span>
      </div>
      <div class="batch-actions">
        <ElButton v-if="isSystemAdmin" type="primary" size="small" :icon="CircleCheck" :disabled="busy"
          @click="openActionDialog('confirm_license', selected, true)">
          批量确认授权{{ selectedUnconfirmedCount ? ` (${selectedUnconfirmedCount})` : '' }}
        </ElButton>
        <ElButton size="small" :icon="VideoPlay" :disabled="busy" @click="openActionDialog('enable', selected, true)">启用</ElButton>
        <ElButton size="small" :icon="VideoPause" :disabled="busy" @click="openActionDialog('disable', selected, true)">停用</ElButton>
        <ElButton v-if="personal || projectId" size="small" type="danger" plain :icon="Delete" :disabled="busy"
          @click="openActionDialog('delete', selected, true)">移除</ElButton>
        <ElButton size="small" link :disabled="busy" @click="clearSelection">取消</ElButton>
      </div>
    </div>

    <p v-if="loading" class="state-text">正在读取字体库…</p>
    <p v-else-if="error" class="state-text" role="alert">{{ error }} <ElButton @click="reload">重试</ElButton></p>
    <p v-else-if="!visible.length" class="state-text">
      {{ query || licenseFilter !== 'all' || enableFilter !== 'all' || typeFilter !== 'all'
        ? '未找到匹配的字体'
        : readOnly
          ? (projectId ? '暂无项目字体' : '暂无系统字体')
          : '暂无字体，可选择授权文件批量上传。' }}
    </p>

    <div v-else class="font-table-frame">
      <ElTable ref="tableRef" :data="visible" class="dp-table" row-key="id" @selection-change="onSelectionChange">
        <ElTableColumn v-if="!readOnly" type="selection" width="52" align="center" />
        <ElTableColumn label="字体文件" min-width="200">
          <template #default="{ row }">
            <div class="file-cell">
              <strong>{{ row.file_name }}</strong>
              <ElTooltip v-if="!projectId" :content="'点击复制完整 SHA-256：' + row.sha256" placement="top">
                <button type="button" class="sha-line" @click="copySha(row.sha256)">
                  <span>{{ row.sha256.slice(0, 12) }}…</span>
                  <ElIcon><CopyDocument /></ElIcon>
                </button>
              </ElTooltip>
            </div>
          </template>
        </ElTableColumn>
        <ElTableColumn label="格式" width="96">
          <template #default="{ row }">
            <span class="kind">{{ row.font_type }}</span>
          </template>
        </ElTableColumn>
        <ElTableColumn label="大小" width="96">
          <template #default="{ row }">
            <span class="tabular muted-text">{{ formatSize(row.size_bytes) }}</span>
          </template>
        </ElTableColumn>
        <ElTableColumn v-if="!projectId" label="来源" width="104">
          <template #default="{ row }">
            <span class="muted-text">
              {{ row.scope_type === 'USER' ? '个人上传' : row.source === 'local' ? '配置目录' : '管理员上传' }}
            </span>
          </template>
        </ElTableColumn>
        <ElTableColumn label="授权状态" width="110">
          <template #default="{ row }">
            <span :class="['tag', row.license_confirmed ? 'green' : 'warn']">
              {{ row.license_confirmed ? '已确认' : '授权待确认' }}
            </span>
          </template>
        </ElTableColumn>
        <ElTableColumn label="启用状态" width="100">
          <template #default="{ row }">
            <span :class="['status-dot', row.is_blocked && (personal || projectId) ? 'blocked' : row.is_enabled ? 'ok' : 'off']">
              {{ row.is_blocked && (personal || projectId) ? '系统已停用' : row.is_enabled ? '已启用' : '已停用' }}
            </span>
          </template>
        </ElTableColumn>
        <ElTableColumn v-if="!readOnly" label="操作" width="118" align="right">
          <template #default="{ row }">
            <div class="icon-ops">
              <ElTooltip v-if="isSystemAdmin && !row.license_confirmed" content="确认授权" placement="top">
                <button type="button" class="icon-btn accent" :disabled="busy"
                  :aria-label="'确认授权 ' + row.file_name"
                  @click="openActionDialog('confirm_license', [row as CadFont], false)">
                  <ElIcon><CircleCheck /></ElIcon>
                </button>
              </ElTooltip>
              <ElTooltip :content="row.is_enabled ? '停用' : '启用'" placement="top">
                <button type="button" class="icon-btn"
                  :disabled="busy || (Boolean(personal || projectId) && row.is_blocked)"
                  :aria-label="(row.is_enabled ? '停用 ' : '启用 ') + row.file_name"
                  @click="handleSingleToggle(row as CadFont)">
                  <ElIcon><component :is="row.is_enabled ? VideoPause : VideoPlay" /></ElIcon>
                </button>
              </ElTooltip>
              <ElTooltip v-if="personal || projectId" content="删除" placement="top">
                <button type="button" class="icon-btn danger" :disabled="busy"
                  :aria-label="'删除 ' + row.file_name"
                  @click="openActionDialog('delete', [row as CadFont], false)">
                  <ElIcon><Delete /></ElIcon>
                </button>
              </ElTooltip>
            </div>
          </template>
        </ElTableColumn>
      </ElTable>
    </div>

    <div class="foot tabular">
      <span>当前显示 {{ visible.length }} 项 · {{ visible.filter(f => f.is_enabled).length }} 项已启用</span>
      <span>
        已打开的图纸会自动检查字体变更。
        <template v-if="projectId && readOnly">当前项目只读。</template>
        <template v-if="isSystemAdmin">配置目录中的新字体会在服务启动时登记。</template>
      </span>
    </div>

    <!-- 统一操作确认弹窗 -->
    <ElDialog v-if="confirmDialog" class="project-dialog" :title="dialogTitle" :model-value="true"
      width="min(500px, 92vw)" align-center :close-on-click-modal="false"
      :show-close="!busy" :close-on-press-escape="!busy" @close="confirmDialog = null">
      <p class="dialog-desc">
        <template v-if="confirmDialog.action === 'confirm_license'">
          服务端将逐项校验字体完整性并记录使用授权声明。单条字体文件异常不会影响其余字体完成授权。
        </template>
        <template v-else-if="confirmDialog.action === 'enable'">
          启用后，后续图纸预览即可匹配所选字体。
        </template>
        <template v-else-if="confirmDialog.action === 'disable'">
          {{ isSystemAdmin
            ? '停用系统字体后，所有项目重新预览时将不再使用这些字体（同摘要的个人和项目字体也将受限）。'
            : '停用后当前目录的后续预览将跳过这些字体。' }}
        </template>
        <template v-else>
          {{ projectId
            ? '将从当前项目移除所选字体归属，所有项目成员的后续预览都会受影响。'
            : '将从我的字体库移除所选字体归属，不影响系统库和其他用户。' }}
        </template>
      </p>

      <div class="target-list">
        <div v-for="item in confirmDialog.targets" :key="item.id" class="target-item">
          <strong>{{ item.file_name }}</strong>
          <span>{{ item.font_type }} · {{ item.license_confirmed ? '已确认' : '待确认' }} · {{ item.is_enabled ? '已启用' : '已停用' }}</span>
        </div>
      </div>

      <label v-if="dialogNeedsLicenseCheck" class="dialog-license">
        <input v-model="dialogLicenseChecked" type="checkbox" :disabled="busy" />
        <span>我确认已获得所选字体的合法使用授权，允许在项目图纸预览中使用。</span>
      </label>

      <label v-if="confirmDialog.action === 'confirm_license'" class="dialog-option">
        <input v-model="dialogAlsoEnable" type="checkbox" :disabled="busy" />
        <span>同时启用其中处于「已停用」状态的字体</span>
      </label>

      <div class="dialog-actions">
        <ElButton :disabled="busy" @click="confirmDialog = null">取消</ElButton>
        <ElButton :type="confirmDialog.action === 'delete' ? 'danger' : 'primary'" :loading="busy"
          :disabled="dialogNeedsLicenseCheck && !dialogLicenseChecked" @click="executeConfirmAction">
          {{ confirmDialog.action === 'delete' ? '确认移除' : '确认执行' }}
        </ElButton>
      </div>
    </ElDialog>
  </div>
</template>

<style scoped>
.font-library { padding: 20px 26px 18px; font-size: 14px; overflow-wrap: anywhere; }
.header-row { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; flex-wrap: wrap; }
h2 { font-size: 18px; font-weight: 600; margin: 0; color: var(--ink); }
.desc { color: var(--muted); font-size: 13px; margin-top: 6px; }
.capacity { display: flex; align-items: center; gap: 10px; margin-top: 10px; font-size: 12px; color: var(--muted); }
progress { height: 8px; width: 150px; accent-color: var(--accent); }
.scope-nav { display: flex; gap: 16px; margin-top: 14px; border-bottom: 1px solid var(--line); }
.font-library .scope-nav button {
  cursor: pointer; padding: 10px 4px; border: 0; border-bottom: 2px solid transparent;
  background: transparent; font: inherit; font-size: 13px; color: var(--muted);
}
.font-library .scope-nav button[aria-pressed=true] { color: var(--accent); border-color: currentColor; font-weight: 600; }
.confirm {
  display: flex; align-items: center; gap: 8px; margin-top: 14px; padding: 10px 12px;
  border-radius: 5px; background: var(--paper); border: 1px solid var(--line);
  font-size: 13px; color: var(--muted); cursor: pointer;
}
.confirm input { margin: 0; flex: none; }
.feedback {
  display: flex; align-items: flex-start; justify-content: space-between; gap: 12px;
  margin-top: 12px; padding: 10px 14px; border-radius: 6px;
  background: var(--tint); border: 1px solid #e4bfab; color: var(--accent); font-size: 13px; line-height: 1.7;
}
.feedback-lines { max-height: 130px; overflow: auto; }
.feedback-close { font-size: 16px; padding: 0 4px; color: inherit; }
.filter-bar {
  display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
  margin: 16px 0 14px;
}
.filter-left { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; flex: 1; min-width: 0; }
.filter-right { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.font-search { width: min(270px, 100%); --el-input-height: 36px; }
.compact-select { height: 36px; font-size: 12px; }
.chip-group { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
.font-library .chip {
  padding: 5px 11px; border-radius: 99px; font-size: 12px;
  background: var(--wash); color: var(--muted); border: 1px solid transparent;
  font-variant-numeric: tabular-nums; white-space: nowrap;
}
.font-library .chip:hover { color: var(--ink); border-color: #d5d1c7; }
.font-library .chip[aria-pressed=true] { background: var(--ink); color: var(--surface); border-color: var(--ink); }
.font-library .chip.warn { background: var(--amber-tint); color: var(--amber); }
.font-library .chip.warn[aria-pressed=true] { background: var(--amber); color: var(--surface); border-color: var(--amber); }
.batch-bar {
  display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
  margin-bottom: 12px; padding: 10px 14px; border-radius: 6px;
  background: var(--tint); border: 1px solid #e4bfab;
}
.batch-summary { font-size: 13px; color: var(--ink); }
.batch-summary strong { color: var(--accent); }
.pending-hint { color: var(--amber); margin-left: 4px; font-size: 12px; }
.batch-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.state-text { padding: 40px 12px; text-align: center; color: var(--muted); font-size: 13px; }
.font-table-frame {
  border: 1px solid var(--line); border-radius: 6px; overflow: hidden;
}
.dp-table {
  --el-table-bg-color: var(--surface);
  --el-table-tr-bg-color: var(--surface);
  --el-table-header-bg-color: var(--wash);
  --el-table-header-text-color: var(--muted);
  --el-table-row-hover-bg-color: #f8f5ee;
  --el-table-border-color: var(--line);
  --el-table-text-color: var(--ink);
  width: 100%;
}
.dp-table :deep(th.el-table__cell) { font-size: 12px; font-weight: 600; padding: 10px 0; }
.dp-table :deep(td.el-table__cell) { padding: 11px 0; }
.dp-table :deep(.cell) { padding-inline: 14px; }
.dp-table :deep(.el-table-column--selection .cell) { padding-inline: 10px; }
.file-cell { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
.sha-line {
  display: inline-flex; align-items: center; gap: 4px; width: fit-content;
  font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  font-size: 11px; color: var(--muted);
}
.sha-line .el-icon { font-size: 12px; }
.sha-line:hover { color: var(--accent); }
.kind { background: var(--tint); color: var(--accent); padding: 2px 7px; border-radius: 4px; font-size: 12px; font-weight: 500; }
.tag { display: inline-block; padding: 2px 8px; border-radius: 4px; font-size: 12px; white-space: nowrap; }
.tag.green { background: var(--green-tint); color: var(--green); }
.tag.warn { background: var(--amber-tint); color: var(--amber); font-weight: 500; }
.status-dot { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; white-space: nowrap; }
.status-dot::before { content: ''; width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
.status-dot.ok { color: var(--green); }
.status-dot.off { color: var(--muted); }
.status-dot.blocked { color: #b63644; }
.icon-ops { display: inline-flex; align-items: center; justify-content: flex-end; gap: 4px; }
.font-library .icon-btn {
  display: inline-grid; place-items: center; width: 30px; height: 30px; border-radius: 5px;
  color: var(--muted); transition: background 0.14s ease, color 0.14s ease;
}
.font-library .icon-btn:enabled:hover { background: var(--tint); color: var(--accent); }
.font-library .icon-btn.accent { color: var(--accent); }
.font-library .icon-btn.danger:enabled:hover { background: #fbecee; color: #b63644; }
.font-library .icon-btn:disabled { opacity: 0.4; cursor: not-allowed; }
.muted-text { color: var(--muted); font-size: 13px; }
.tabular { font-variant-numeric: tabular-nums; }
.foot {
  display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
  margin-top: 14px; padding-top: 12px; font-size: 12px; color: var(--muted);
  border-top: 1px solid var(--line);
}
.dialog-desc { margin-top: 0; font-size: 13px; color: var(--muted); line-height: 1.6; }
.target-list {
  margin-top: 14px; max-height: 170px; overflow-y: auto; padding: 10px 12px;
  border-radius: 6px; background: var(--paper); border: 1px solid var(--line);
  display: flex; flex-direction: column; gap: 8px;
}
.target-item { display: flex; justify-content: space-between; gap: 10px; font-size: 12px; }
.target-item strong { font-size: 13px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.target-item span { color: var(--muted); white-space: nowrap; }
.dialog-license {
  display: flex; align-items: flex-start; gap: 8px; margin-top: 14px; padding: 11px 12px;
  border-radius: 6px; background: var(--tint); border: 1px solid #e4bfab;
  font-size: 13px; color: var(--ink); cursor: pointer;
}
.dialog-option {
  display: flex; align-items: center; gap: 8px; margin-top: 12px;
  font-size: 13px; color: var(--muted); cursor: pointer;
}
.dialog-license input, .dialog-option input { margin: 2px 0 0; flex: none; }
@media (max-width: 650px) {
  .font-library { padding: 16px 14px; }
  .font-search { width: 100%; }
}
</style>
