<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElButton } from 'element-plus'
import { listFonts, setFont, uploadFonts, removeFont, type CadFont } from '../api/fonts'
import { errorMessage } from '../api'
import { useQuery } from '../composables/useQuery'

const { personal = false } = defineProps<{ personal?: boolean }>()
const system = ref(false)
const { data, error, loading, reload } = useQuery(signal => listFonts(signal, personal))
const readOnly = computed(() => personal && system.value)
const entries = computed(() => data.value?.items.filter(item =>
  item.scope_type === (personal && !system.value ? 'USER' : 'SYSTEM')) ?? [])
const busy = ref(false)
const confirmed = ref(false)
const query = ref('')
const input = ref<HTMLInputElement>()
const results = ref<string[]>([])
const visible = computed(() => entries.value.filter(item =>
  (item.file_name + ' ' + item.font_type).toLowerCase().includes(query.value.trim().toLowerCase())))

/** 批量选择后按顺序校验，某个字体失败时仍继续其他文件。 */
async function register() {
  const files = Array.from(input.value?.files ?? [])
  if (!confirmed.value || busy.value || !files.length) return
  busy.value = true
  results.value = []
  try {
    const batch = await uploadFonts(files, personal, confirmed.value)
    results.value = batch.messages
    if (batch.added) reload()
  } finally {
    busy.value = false
    if (input.value) input.value.value = ''
  }
}

/** 删除个人归属时保留系统版本和其他用户的相同文件。 */
async function remove(item: CadFont) {
  if (busy.value || item.scope_type !== 'USER' || !window.confirm('从我的字体库移除 ' + item.file_name + '？其他用户不受影响。')) return
  busy.value = true
  try {
    await removeFont(item)
    results.value = [item.file_name + ' 已从个人库移除']
    reload()
  } catch (cause) {
    results.value = [errorMessage(cause)]
  } finally {
    busy.value = false
  }
}

/** 切换当前目录的状态，系统目录的停用操作影响所有项目。 */
async function update(item: CadFont, enabled: boolean) {
  if (busy.value) return
  if (enabled && !item.license_confirmed && !window.confirm('确认有权在项目预览中使用 ' + item.file_name + '？')) return
  if (!personal && !enabled && !window.confirm('停用后所有项目重新预览时将不再使用 ' + item.file_name + '，确认停用？')) return
  busy.value = true
  try {
    const changed = await setFont(item, enabled, personal)
    Object.assign(item, changed)
    results.value = [item.file_name + (enabled ? ' 已启用' : ' 已停用')]
    reload()
  } catch (cause) {
    results.value = [errorMessage(cause)]
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="font-library" :aria-busy="busy || loading">
    <div class="row">
      <div>
        <h2>{{ personal ? '我的字体库' : '系统字体库' }}</h2>
        <p>{{ personal ? '个人字体仅自己可见，同名时优先使用个人版本' : '所有项目共享' }} · SHX、TTF、TTC、OTF · 单个文件最多 32 MiB</p>
        <p v-if="personal && data" class="capacity">
          <progress :value="data.used_bytes" :max="data.quota_bytes" aria-label="个人字体容量" />
          已用 {{ (data.used_bytes / 1048576).toFixed(2) }} / {{ data.quota_bytes / 1048576 }} MiB
        </p>
      </div>
      <input ref="input" type="file" multiple hidden accept=".shx,.ttf,.ttc,.otf" aria-label="选择字体文件" @change="register" />
      <ElButton v-if="!readOnly" type="primary" :disabled="busy || !confirmed" @click="input?.click()">{{ busy ? '处理中…' : '批量上传字体' }}</ElButton>
    </div>
    <nav v-if="personal" aria-label="字体来源">
      <button v-for="item in [false, true]" :key="String(item)" :aria-pressed="system === item" :disabled="busy"
        @click="system = item; query = ''; results = []">{{ item ? '系统字体（只读）' : '个人字体' }}</button>
    </nav>
    <label v-if="!readOnly" class="confirm"><input v-model="confirmed" type="checkbox" :disabled="busy" /> 我确认有权在项目预览中使用所上传的字体</label>
    <div v-if="results.length" class="feedback" role="status"><div v-for="(message, i) in results" :key="i">{{ message }}</div></div>
    <div class="row font-filters">
      <input v-model="query" class="field-control" type="search" placeholder="搜索文件名或格式" aria-label="搜索字体" />
      <span>{{ visible.length }} 项 · {{ visible.filter(f => f.is_enabled).length }} 项已启用</span>
    </div>
    <p v-if="loading">正在读取字体库…</p>
    <p v-else-if="error" role="alert">{{ error }} <ElButton @click="reload">重试</ElButton></p>
    <p v-else-if="!visible.length">{{ query ? '未找到匹配的字体' : readOnly ? '暂无系统字体' : '暂无字体，可选择授权文件批量上传。' }}</p>
    <div v-for="item in visible" :key="item.id" class="row record">
      <div>
        <strong>{{ item.file_name }}</strong>
        <span class="kind">{{ item.font_type }}</span>
        <p>{{ (item.size_bytes / 1024).toFixed(1) }} KiB · {{ item.scope_type === 'USER' ? '个人上传' : item.source === 'local' ? '配置目录' : '管理员上传' }}
          · {{ item.license_confirmed ? '已确认授权' : '授权待确认' }}</p>
        <details><summary>SHA-256</summary><code>{{ item.sha256 }}</code></details>
      </div>
      <div class="actions">
        <span :class="{ active: item.is_enabled }">{{ item.is_blocked && personal ? '系统已停用' : item.is_enabled ? '已启用' : '已停用' }}</span>
        <ElButton v-if="!personal && !item.license_confirmed && item.is_enabled" link type="primary" :disabled="busy" @click="update(item, true)">确认授权</ElButton>
        <ElButton v-if="personal && !readOnly" link type="danger" :disabled="busy" :aria-label="'删除 ' + item.file_name"
          @click="remove(item)">删除</ElButton>
        <ElButton v-if="!readOnly" :disabled="busy || (personal && item.is_blocked)" :aria-label="(item.is_enabled ? '停用 ' : '启用 ') + item.file_name"
          @click="update(item, !item.is_enabled)">{{ item.is_enabled ? '停用' : '启用' }}</ElButton>
      </div>
    </div>
    <p class="foot">字体变更后，在图纸预检中点「重新检测」即可应用。<template v-if="!personal">配置目录中的新字体会在服务启动时登记。</template></p>
  </div>
</template>

<style scoped>
nav, .capacity { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin: 16px 0; }
progress { height: 9px; accent-color: var(--accent); }
nav { border-bottom: 1px solid var(--line); }
.font-library nav button { cursor: pointer; padding: 10px; border: 0; border-bottom: 2px solid transparent; background: transparent; font: inherit; color: var(--muted); }
.font-library nav button[aria-pressed=true] { color: var(--accent); border-color: currentColor; font-weight: 600; }
.font-library { padding: 22px 26px; font-size: 14px; overflow-wrap: anywhere; }
.row, .actions, .confirm { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
.row { justify-content: space-between; }
.row > div { min-width: 0; }
h2 { font-size: 19px; font-weight: 600; margin: 0; }
p, .font-filters, details, .confirm { color: var(--muted); font-size: 13px; margin-top: 7px; }
.confirm { margin-block: 16px; gap: 6px; }
.confirm input { margin: 0; }
@media (max-width: 650px) {
  .confirm { flex-wrap: nowrap; align-items: flex-start; }
  .font-filters input[type="search"] { width: 100%; }
}
.font-filters { padding: 12px 0; }
.font-filters input { width: min(290px, 100%); font-size: 14px; }
.record { border-top: 1px solid var(--line); padding: 16px 0; }
.kind, .feedback { background: var(--tint); padding: 4px 8px; border-radius: 5px; font-size: 12px; color: var(--accent); }
.kind { margin-left: 8px; }
.feedback { line-height: 2; max-height: 150px; overflow: auto; }
summary { cursor: pointer; }
.active { color: var(--accent); }
.foot { padding-block: 12px; border-top: 1px solid var(--line); }
@media (max-width: 650px) { .font-library { padding: 16px; } }
</style>
