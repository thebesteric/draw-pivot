<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Aim, Close, Delete, EditPen, Hide, Refresh, View } from '@element-plus/icons-vue'
import { ElIcon } from 'element-plus'
import { errorMessage } from '../api'
import { roomApi, type Calibration, type DrawingGroup, type GroupInput, type RoomCatalog,
  type RoomDetail, type RoomResult, type RoomSummary } from '../api/room'
import type { Bounds, Point } from '../types/cad'
import CadRoomEditor from './CadRoomEditor.vue'
import RoomBatchPanel from './RoomBatchPanel.vue'
import RoomGroups from './RoomGroups.vue'
import RoomMap from './RoomMap.vue'

const props = defineProps<{
  projectId: string
  fileId: string
  sha256: string
  writable: boolean
  unit: string
  calibration?: Calibration
  selection?: Bounds
  view: number[]
  ratio: number
  picking: boolean
}>()
const emit = defineEmits<{
  range: [value?: Bounds]; close: []; select: []; point: []; restore: [result: RoomResult]; fit: [bounds: Bounds]
  basis: [value: NonNullable<DrawingGroup['basis']>]
}>()
const controller = new AbortController()
const api = roomApi(props.projectId, props.fileId, controller.signal)
const catalog = ref<RoomCatalog>({ current: false, rooms: [], groups: [] })
const ready = ref(false)
const busy = ref(false)
const error = ref('')
const compact = ref(false)
const showGroups = ref(false)
const groupsPanel = ref<InstanceType<typeof RoomGroups>>()
const editor = ref<InstanceType<typeof CadRoomEditor>>()
const editing = ref(false)
const batch = ref(false)
const batchGroup = ref<string>()
const draft = ref<RoomResult>()
const reviewSource = ref<string>()
const previousRange = ref<Bounds>()
const batchPanel = ref<InstanceType<typeof RoomBatchPanel>>()
const activeId = ref<string>()
const selected = ref(new Set<string>())
const hidden = ref(new Set<string>())
const filters = ref({ floor: '', zone: '', scheme: '' })
const fields = ['floor', 'zone', 'scheme'] as const
const names = { floor: '楼层', zone: '区域', scheme: '方案' }
const editable = computed(() => ready.value && catalog.value.current && props.writable)
const groups = computed(() => new Map(catalog.value.groups.map(g => [g.id, g])))
const matching = computed(() => catalog.value.groups.filter(g => fields.every(k => !filters.value[k] || filters.value[k] === g[k])))
const rows = computed(() => {
  const ids = new Set(matching.value.map(g => g.id))
  return catalog.value.rooms.filter(r => ids.has(r.group_id))
})
const checked = computed(() => rows.value.filter(r => selected.value.has(r.id)))
const visible = computed(() => {
  const target = groups.value.get(batchGroup.value ?? '')
  return (batch.value ? catalog.value.rooms : rows.value).filter(r => {
    if (hidden.value.has(r.id) || (editing.value && r.id === activeId.value)) return false
    const group = groups.value.get(r.group_id)
    return !batch.value || (!!target && group?.floor === target.floor && group.scheme === target.scheme)
  })
})
const colors = computed(() => new Map(catalog.value.rooms.map((r, index) => [r.id, 'hsl(' + (158 + index * 137.508) % 360 + ' 67% 37%)'])))
const totals = computed(() => {
  const result = new Map<string, RoomSummary[]>()
  for (const row of rows.value) {
    const list = result.get(row.group_id) ?? []
    list.push(row)
    result.set(row.group_id, list)
  }
  return result
})

/** 对完整精度的平方米求和，仅在显示时舍入。 */
function area(items: RoomSummary[]) {
  return (items.reduce((total, item) => total + item.area_mm2, 0) / 1e6).toFixed(2) + ' m²'
}

/** 同名房间也显示完整的楼层、区域、方案组合。 */
function label(id: string) {
  const g = groups.value.get(id)
  return g ? [g.floor, g.zone, g.scheme].join(' · ') : ''
}

/** 目录刷新后清除已删除编号，避免统计和批量操作引用幽灵对象。 */
async function refresh() {
  const value = await api.catalog()
  if (controller.signal.aborted) return
  catalog.value = value
  ready.value = true
  const ids = new Set(value.rooms.map(r => r.id))
  for (const set of [selected.value, hidden.value]) for (const id of set) if (!ids.has(id)) set.delete(id)
  for (const key of fields) if (!value.groups.some(g => g[key] === filters.value[key])) filters.value[key] = ''
}

/** 串行执行目录操作，删除或分组冲突时保留上下文并允许刷新。 */
async function run(task: () => Promise<void>) {
  if (busy.value) return
  busy.value = true
  error.value = ''
  try {
    await task()
  } catch (cause) {
    if (!controller.signal.aborted) error.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

/** 筛选后清空勾选，批量操作只作用于当前筛选结果。 */
function filter(group?: DrawingGroup) {
  filters.value = { floor: group?.floor ?? '', zone: group?.zone ?? '', scheme: group?.scheme ?? '' }
  selected.value.clear()
  showGroups.value = false
}

/** 隐藏与勾选相互独立，不触碰底图的图层和永久房间记录。 */
function visibility(items: RoomSummary[], show: boolean) {
  for (const item of items) {
    if (show) hidden.value.delete(item.id)
    else hidden.value.add(item.id)
  }
}

/** 用实际轮廓的并集范围定位，收起面板以免遮挡目标。 */
function locate(items: RoomSummary[]) {
  if (!items.length) return
  const bounds: Bounds = { min: [Infinity, Infinity], max: [-Infinity, -Infinity] }
  for (const item of items) for (const point of item.shape.boundary) {
    for (let i = 0; i < 2; i++) {
      bounds.min[i] = Math.min(bounds.min[i], point[i])
      bounds.max[i] = Math.max(bounds.max[i], point[i])
    }
  }
  visibility(items, true)
  emit('fit', bounds)
  compact.value = true
}

/** 只有明确点击编辑才传入已有房间编号，新增始终拥有独立草稿。 */
function open(item?: RoomSummary) {
  activeId.value = item?.id
  editing.value = true
  error.value = ''
}

/** 有多个匹配分组时要求手动选择，防止扫错楼层或方案。 */
function startBatch() {
  batchGroup.value = matching.value.length === 1 ? matching.value[0].id : undefined
  batch.value = true
}

/** 批量候选始终作为新房间，仅转交待高亮的实例编号，不套用试算结果。 */
function review(value: RoomResult, source?: string) {
  previousRange.value = props.selection
  draft.value = value
  reviewSource.value = source
  open()
}

/** 返回批量清单时恢复原选框，已保存的房间按最新目录重新比对。 */
function leaveEditor() {
  if (batch.value) {
    emit('range', previousRange.value)
    if (activeId.value) batchPanel.value?.rescan()
  }
  draft.value = undefined
  reviewSource.value = undefined
  editing.value = false
}

/** 保存后刷新分组基准和统计，同时保留校正面板供继续核对。 */
function saved(room: RoomDetail) {
  activeId.value = room.id
  if (batch.value && !batchGroup.value) batchGroup.value = room.group_id
  hidden.value.delete(room.id)
  if (!matching.value.some(g => g.id === room.group_id)) filter()
  void run(refresh)
}

/** 校正中关闭整个房间工具时先检查未保存修改。 */
function close() {
  if (busy.value || (editing.value && !editor.value?.close())) return
  emit('close')
}
/** 只把点击位置交给当前编辑器，列表状态不发起识别。 */
function recognizePoint(point: Point) {
  if (editing.value) void editor.value?.recognizePoint(point)
}
defineExpose({ close, recognizePoint })

/** 删除前明确房名与分组，不使用名称作为数据库定位条件。 */
function remove(room: RoomSummary) {
  if (!window.confirm('删除「' + label(room.group_id) + '」中的房间「' + room.shape.name + '」？仅删除房间记录，原图保持不变。')) return
  void run(async () => {
    await api.remove(room)
    await refresh()
  })
}

/** 分组变更提交成功后显示最新成员关系。 */
function saveGroup(input: GroupInput, previous?: DrawingGroup) {
  void run(async () => {
    await api.saveGroup(input, previous)
    groupsPanel.value?.finish()
    await refresh()
  })
}

/** 删除空分组前核对名称，最终成员校验由服务器锁内执行。 */
function removeGroup(group: DrawingGroup) {
  if (!window.confirm('删除空分组「' + label(group.id) + '」？')) return
  void run(async () => {
    await api.removeGroup(group)
    await refresh()
  })
}

onMounted(() => run(refresh))
onBeforeUnmount(() => controller.abort())
</script>

<template>
  <RoomMap v-if="visible.length" :rooms="visible" :colors="colors" :selected="selected" :view="view" :ratio="ratio" />
  <RoomBatchPanel v-if="batch" ref="batchPanel" v-bind="props" v-model:group-id="batchGroup"
    :groups="catalog.groups" :suspended="editing || picking" :disabled="busy || !editable"
    @close="batch = false" @select="emit('select')" @fit="emit('fit', $event)" @review="review" @basis="emit('basis', $event)" />
  <CadRoomEditor v-if="editing" ref="editor" v-bind="props" :writable="editable && !busy" :groups="catalog.groups"
    :room-id="activeId" :initial-result="draft" :initial-source="reviewSource"
    :initial-group="batch ? batchGroup : matching.length === 1 ? matching[0]?.id : undefined"
    @close="leaveEditor" @select="emit('select')" @point="emit('point')" @fit="emit('fit', $event)" @restore="emit('restore', $event)"
    @basis="emit('basis', $event)" @saved="saved" />
  <section v-else-if="!picking && !batch" class="manager" :class="{ compact }" aria-label="房间管理">
    <header>
      <strong>房间管理 · {{ rows.length }}</strong>
      <button v-if="!compact" aria-label="刷新房间列表" :disabled="busy" @click="run(refresh)"><ElIcon><Refresh /></ElIcon></button>
      <button @click="compact = !compact">{{ compact ? '展开列表' : '收起' }}</button>
      <button aria-label="关闭房间管理" @click="close"><ElIcon><Close /></ElIcon></button>
    </header>
    <template v-if="!compact">
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="busy" role="status">正在更新房间列表…</p>
      <template v-if="ready">
        <p v-if="!editable">{{ catalog.current ? '只读模式' : '历史主图，仅可查看' }}</p>
        <div class="actions">
          <button v-if="editable && !showGroups" class="primary" :disabled="busy" @click="open()">＋ 新增房间</button>
          <button v-if="editable && !showGroups" :disabled="busy" @click="startBatch">批量识别</button>
          <button :disabled="busy" @click="showGroups = !showGroups">{{ showGroups ? '返回房间列表' : '分组管理' }}</button>
        </div>
        <RoomGroups v-if="showGroups" ref="groupsPanel" :catalog="catalog" :writable="editable" :busy="busy"
          @filter="filter" @save="saveGroup" @remove="removeGroup" />
        <template v-else>
          <div v-if="catalog.groups.length" class="filters">
            <select v-for="field in fields" :key="field" v-model="filters[field]" :aria-label="'筛选' + names[field]" @change="selected.clear()">
              <option value="">全部{{ names[field] }}</option>
              <option v-for="text in new Set(catalog.groups.map(g => g[field]))" :key="text" :value="text">{{ text }}</option>
            </select>
          </div>
          <p v-if="!rows.length">{{ catalog.rooms.length ? '当前筛选范围内没有房间。' : '暂无已确认房间。' }}</p>
          <template v-else>
            <div class="total"><strong>{{ rows.length }} 个房间</strong><b>{{ area(rows) }}</b></div>
            <details>
              <summary>分组面积统计</summary>
              <p v-for="[id, items] in totals" :key="id">{{ label(id) }} · {{ items.length }} 间 · {{ area(items) }}</p>
              <p>按房间净面积相加，重叠部分与不同方案分别计入。</p>
            </details>
            <div class="actions">
              <button @click="visibility(rows, true)">全部显示</button>
              <button @click="visibility(rows, false)">全部隐藏</button>
              <button @click="locate(rows)">定位全部</button>
            </div>
            <div class="batch">
              <label><input type="checkbox" aria-label="全选筛选结果" :checked="checked.length === rows.length"
                :indeterminate="!!checked.length && checked.length < rows.length"
                @change="selected = checked.length === rows.length ? new Set() : new Set(rows.map(r => r.id))" />
                已选 {{ checked.length }} 间 · {{ area(checked) }}</label>
              <div v-if="checked.length" class="actions">
                <button @click="visibility(checked, true)">显示所选</button>
                <button @click="visibility(checked, false)">隐藏所选</button>
                <button @click="locate(checked)">定位所选</button>
              </div>
            </div>
            <article v-for="r in rows" :key="r.id" :data-id="r.id">
              <label><input v-model="selected" type="checkbox" :aria-label="'选择 ' + r.shape.name" :value="r.id" />
                <span class="room-dot" :style="{ background: colors.get(r.id) }" aria-hidden="true"></span>
                <strong>{{ r.shape.name }}</strong></label>
              <span>{{ area([r]) }}</span>
              <p>{{ label(r.group_id) }} · V{{ r.version }}</p>
              <div class="actions">
                <button :aria-pressed="!hidden.has(r.id)" @click="visibility([r], hidden.has(r.id))">
                  <ElIcon><Hide v-if="hidden.has(r.id)" /><View v-else /></ElIcon>{{ hidden.has(r.id) ? '显示' : '隐藏' }}
                </button>
                <button @click="locate([r])"><ElIcon><Aim /></ElIcon>定位</button>
                <button :disabled="busy" @click="open(r)"><ElIcon><EditPen /></ElIcon>{{ editable ? '编辑' : '查看' }}</button>
                <button v-if="editable" :disabled="busy" @click="remove(r)"><ElIcon><Delete /></ElIcon>删除</button>
              </div>
            </article>
          </template>
        </template>
      </template>
    </template>
  </section>
</template>

<style scoped>
.manager {
  position: absolute; top: 8px; right: 8px; max-height: calc(100% - 16px); width: min(352px, calc(100% - 16px));
  padding: 0 14px 12px; border-radius: 8px; overflow: auto; color: var(--ink); background: var(--surface);
  box-shadow: 0 3px 16px #29292326; font-size: 13px; line-height: 1.55; overflow-wrap: anywhere;
}
.manager.compact { width: fit-content; max-width: calc(100% - 16px); padding-bottom: 0; }
header, .actions, .filters, label, .total { display: flex; gap: 6px; align-items: center; }
header { position: sticky; top: 0; z-index: 1; padding: 9px 0; background: var(--surface); }
header strong { flex: 1; font-size: 14px; }
.manager :deep(button) {
  display: inline-flex; align-items: center; gap: 3px; padding: 5px 7px; background: var(--wash);
  color: var(--ink); border-radius: 5px; cursor: pointer; font-size: 12px;
}
.manager :deep(button.primary) { background: var(--accent); color: white; }
.manager :deep(button:hover:not(:disabled)) { color: var(--accent); background: var(--tint); }
.manager :deep(button:disabled) { opacity: .5; cursor: default; }
.manager header button { color: var(--accent); background: transparent; }
.actions { flex-wrap: wrap; margin: 6px 0; }
.filters { margin: 10px 0; }
select { flex: 1; min-width: 0; padding: 5px 2px; color: inherit; border: 1px solid var(--line); border-radius: 5px; background: var(--surface); }
.total { background: var(--green-tint); padding: 9px; border-radius: 5px; color: var(--green); justify-content: space-between; }
.total b { font-size: 18px; }
details { margin: 8px 0; }
summary, label { cursor: pointer; }
p { color: var(--muted); margin: 5px 0; font-size: 12px; }
p[role=alert] { color: var(--amber); }
.batch { padding: 7px 0; border-top: 1px solid var(--line); }
article {
  display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center;
  gap: 5px 10px; padding: 14px 0; border-top: 1px solid var(--line); container-type: inline-size;
}
article label { gap: 8px; font-size: 14px; }
article input { width: 14px; height: 14px; margin: 0; flex: none; }
.room-dot { width: 10px; height: 10px; border-radius: 50%; flex: none; }
article > span { font-variant-numeric: tabular-nums; white-space: nowrap; }
article p { grid-column: 1 / -1; margin: 0; padding-left: 40px; }
article .actions { grid-column: 1 / -1; margin: 6px 0 0; gap: 8px; }
article .actions button {
  flex: 1 0 0; justify-content: center; gap: 6px; min-height: 34px; padding: 6px 4px;
  font-size: 13px; line-height: 20px; white-space: nowrap;
}
article .actions .el-icon { flex: none; font-size: 16px; }
@container (max-width: 275px) {
  article .actions button { flex-basis: calc(50% - 4px); }
}
</style>
