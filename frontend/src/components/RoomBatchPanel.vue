<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { errorMessage } from '../api'
import PlanTitleReview from './PlanTitleReview.vue'
import RoomVisionReview from './RoomVisionReview.vue'
import { roomApi, type BatchItem, type BatchResult, type Calibration, type DrawingGroup, type PlanResult, type ReviewTarget, type RoomResult } from '../api/room'
import type { Bounds } from '../types/cad'

const props = defineProps<{
  projectId: string
  fileId: string
  sha256: string
  groups: DrawingGroup[]
  unit: string
  calibration?: Calibration
  selection?: Bounds
  view: number[]
  ratio: number
  suspended: boolean
  disabled: boolean
}>()
defineOptions({ inheritAttrs: false })
const groupId = defineModel<string>('groupId')
const emit = defineEmits<{
  close: []; select: []; fit: [value: Bounds]; review: [value: RoomResult, source?: string]
  basis: [value: NonNullable<DrawingGroup['basis']>]
}>()
const controller = new AbortController()
const api = roomApi(props.projectId, props.fileId, controller.signal)
const result = ref<BatchResult>()
const error = ref('')
const progress = ref('')
const compact = ref(false)
type ScanMode = 'all' | 'selection' | 'plan'
const mode = ref<ScanMode>('all')
const active = ref<BatchItem>()
const pending = ref(false)
const target = computed(() => props.groups.find(g => g.id === groupId.value))
const basis = computed(() => ({
  sha256: props.sha256, unit: props.unit || null, calibration: props.unit === 'custom' ? props.calibration ?? null : null,
}))
// 编辑器恢复自定义标定时会创建新对象，按实际数值比较才能保留同一标定下的清单。
const basisKey = computed(() => JSON.stringify(basis.value))
const plans = ref<PlanResult>()
const planLoading = ref(false)
const planError = ref('')
const planIndex = ref(-1)
const regions = computed(() => plans.value?.regions ?? [])
const selectedPlan = computed(() => regions.value[planIndex.value])
const retry = ref(0)
const reviewPending = computed(() => regions.value.filter(r => r.title_issue && !r.confirmed_title))
const issueNames = { DUPLICATE: '重名', MISSING: '缺图名', AMBIGUOUS: '归属待核' }
const titleError = ref('')

/** 用户主动确认才落库。核对图名不要求提前选择楼层，也不修改当前候选。 */
async function confirmTitle(title: string | null) {
  const region = selectedPlan.value
  if (!region || progress.value || props.disabled) return
  titleError.value = ''
  progress.value = '正在保存复核…'
  try {
    const updated = await api.reviewPlan(basis.value, region, title)
    if (!controller.signal.aborted && region === selectedPlan.value) regions.value[planIndex.value] = updated
  } catch (cause) {
    if (!controller.signal.aborted && region === selectedPlan.value) titleError.value = errorMessage(cause)
  } finally {
    progress.value = ''
  }
}
watch(selectedPlan, () => { titleError.value = '' })

// 分区只依赖主图和标定。切换方案后仍可对同一位置重新识别，旧比例的响应不能落入新清单。
watch([basisKey, retry], async (_, __, onCleanup) => {
  plans.value = undefined
  planIndex.value = -1
  planError.value = ''
  planLoading.value = false
  if (!props.unit || (props.unit === 'custom' && !props.calibration)) return
  const request = new AbortController()
  onCleanup(() => request.abort())
  planLoading.value = true
  try {
    const value = await api.detectPlans(basis.value, request.signal)
    if (!request.signal.aborted) plans.value = value
  } catch (cause) {
    if (!request.signal.aborted) planError.value = errorMessage(cause)
  } finally {
    if (!request.signal.aborted) planLoading.value = false
  }
}, { immediate: true })

/** 查看所有平面或其中一个，切换时清空上一轮结果，不修改分组及手动选区。 */
function focusPlan(index: number) {
  if (progress.value || !regions.value.length) return
  reset()
  planIndex.value = index
  const ranges = selectedPlan.value ? [selectedPlan.value] : regions.value
  emit('fit', {
    min: [Math.min(...ranges.map(p => p.bounds.min[0])), Math.min(...ranges.map(p => p.bounds.min[1]))],
    max: [Math.max(...ranges.map(p => p.bounds.max[0])), Math.max(...ranges.map(p => p.bounds.max[1]))],
  })
}

const ready = computed(() => !props.disabled && !progress.value && (!props.groups.length || target.value)
  && props.unit && (props.unit !== 'custom' || props.calibration))
const items = computed(() => result.value?.items ?? [])
const candidates = computed(() => items.value.filter(item => !item.reason))
const pointCount = computed(() => items.value.length - candidates.value.length)
const choices = ref<Record<number, number>>({})
const issues = computed(() => {
  // 只折叠服务端明确关联的点。按首个点在原清单中的位置编号，切换组内点时编号不变。
  const grouped = new Map<number, number[]>()
  for (const group of result.value?.review_groups ?? []) {
    for (const index of group) grouped.set(index, group)
  }
  return items.value.flatMap((item, index) => {
    if (!item.reason) return []
    const group = grouped.get(index) ?? [index]
    if (group[0] !== index) return []
    const members = group.map(i => items.value[i])
    return [{ item: members[choices.value[index] ?? 0], members, index }]
  })
})
const visible = computed(() => pending.value ? issues.value : candidates.value.map((item, index) => ({ item, members: [item], index })))
const evidence: Record<string, string> = {
  COLUMN: '柱边', FRAME: '边框与开启弧', REVEAL: '对侧洞口', SWING: '门扇',
  GLAZING: '组合窗框', SEAM: '共线微缝', JUNCTION: '垂直接头',
}
const reasons: Record<string, string> = {
  POINT_CONFLICT: '内部闭环、隔墙或房名冲突',
  POINT_ON_WALL: '定位点在墙上',
  POINT_TOO_SMALL: '小空间或构件，请核对',
  POINT_COLUMN: '柱体与房间轮廓重叠',
  POINT_SHAFT: '疑似井道',
  POINT_WALL_BAND: '疑似不规则墙带',
  POINT_TOO_LARGE: '可能是整层外框',
  POINT_NO_WALLS: '附近缺少直墙',
  POINT_SEARCH_LIMIT: '未找到闭合边界',
  COMPLEX_BOUNDARY: '边界过于复杂',
  ROOM_OVERLAP: '与已确认房间重叠',
  ROOM_TOO_DENSE: '图元密集，请缩小选区',
}

/** 切换楼层方案或标定时清除上一轮的叠图和错误。 */
function reset() {
  result.value = undefined
  choices.value = {}
  active.value = undefined
  error.value = ''
}
watch([groupId, basisKey], reset)
watch(() => props.selection, () => {
  if (props.suspended || !result.value) return
  const range = result.value.selection
  if (mode.value === 'selection' && (!props.selection || range.min.some((n, i) => n !== props.selection!.min[i])
    || range.max.some((n, i) => n !== props.selection!.max[i]))) reset()
})

/** 快照输入条件，忽略等待过程中切换了主图比例或分组的响应。 */
async function run(label: string, task: () => Promise<() => void>) {
  if (!ready.value) return
  progress.value = label
  error.value = ''
  const original = basisKey.value
  const group = groupId.value
  try {
    const finish = await task()
    if (!controller.signal.aborted && original === basisKey.value && group === groupId.value && !props.disabled) finish()
  } catch (cause) {
    if (!controller.signal.aborted) error.value = errorMessage(cause)
  } finally {
    progress.value = ''
  }
}

/** 整图请求省略范围，保证服务器采用原件范围而非当前缩放窗口。 */
function scan(source: ScanMode) {
  const selection = source === 'plan' ? selectedPlan.value?.bounds : source === 'selection' ? props.selection : undefined
  if (source !== 'all' && !selection) return
  mode.value = source
  if (source !== 'plan') planIndex.value = -1
  reset()
  void run('正在分析墙线并核验房间…', async () => {
    const value = await api.recognizeBatch({ ...basis.value, group_id: groupId.value, selection })
    return () => {
      result.value = value
      pending.value = !candidates.value.length && !!issues.value.length
      emit('fit', value.selection)
    }
  })
}

/** 保存后等父面板恢复原选区和新分组，再用服务端目录核对剩余候选。 */
async function rescan() {
  reset()
  await nextTick()
  if (!props.disabled) scan(mode.value)
  else {
    // 保存后可以立即返回。等待目录更新完成，再使用服务器新建的默认分组。
    awaitingCatalog.value = true
  }
}
const awaitingCatalog = ref(false)
watch(() => props.disabled, disabled => {
  if (!disabled && awaitingCatalog.value) {
    awaitingCatalog.value = false
    scan(mode.value)
  }
})
defineExpose({ rescan })

/** 仅在打开指定条目时请求墙段和来源，不传递任何其他房间的排除信息。 */
function review(item: BatchItem, source?: string) {
  active.value = item
  void run('正在读取房间证据…', async () => {
    const value = await api.recognizePoint({ ...basis.value, point: item.seed })
    return () => emit('review', value, source)
  })
}

/** 只展示本轮服务端匹配的原图实例，保留旧版批量结果的兼容性。 */
function targetsFor(item: BatchItem): ReviewTarget[] {
  const targets = result.value?.review_targets
  if (!targets) return []
  return (item.review_sources ?? []).flatMap(source => Object.hasOwn(targets, source) ? [targets[source]] : [])
}

/** 切换组内原始点时保留清单，叠图、内环和单间校正跟随同一定位点。 */
function choosePoint(index: number, members: BatchItem[], event: Event) {
  const selected = (event.target as HTMLSelectElement).selectedIndex
  if (!members[selected]) return
  choices.value[index] = selected
  active.value = members[selected]
  emit('fit', active.value.bounds)
}

/** 定位时收起列表，留出主图核对空间。 */
function locate(item: BatchItem, bounds: Bounds = item.bounds) {
  active.value = item
  compact.value = true
  emit('fit', bounds)
}
onBeforeUnmount(() => controller.abort())
</script>

<template>
  <template v-if="!suspended">
    <svg v-if="regions.length && !result && !progress && ratio" class="batch-map" aria-label="自动平面分区叠图" :viewBox="view.join(' ')">
      <g v-for="(region, i) in regions" :key="i" :color="i === planIndex ? '#b95012' : '#176aa1'">
        <rect :x="region.bounds.min[0]" :y="-region.bounds.max[1]" :width="region.bounds.max[0] - region.bounds.min[0]"
          :height="region.bounds.max[1] - region.bounds.min[1]" stroke="currentColor" :stroke-width="i === planIndex ? 3 : 1.6"
          stroke-dasharray="8 3" vector-effect="non-scaling-stroke" fill="currentColor" :fill-opacity="i === planIndex ? .08 : .035" />
        <g :transform="'translate(' + (region.bounds.min[0] + region.bounds.max[0]) / 2 + ' ' +
          -(region.bounds.min[1] + region.bounds.max[1]) / 2 + ') scale(' + 1 / ratio + ')'"
          class="marker" @click="focusPlan(i)">
          <circle r="13" fill="currentColor" stroke="white" stroke-width="2" />
          <text text-anchor="middle" dominant-baseline="central" fill="white" font-size="13">{{ i + 1 }}</text>
        </g>
      </g>
    </svg>
    <svg v-if="visible.length" class="batch-map" aria-label="批量识别叠图" :viewBox="view.join(' ')">
      <g transform="scale(1 -1)" :color="pending ? '#c45917' : '#057764'">
        <g v-for="({ item }, i) in visible" :key="i" stroke="currentColor" fill="currentColor"
          :stroke-width="active === item ? 4 : 2" :fill-opacity="active === item ? .26 : .10">
          <polygon v-if="item.shape" :points="item.shape.boundary.map(p => p.join(',')).join(' ')" vector-effect="non-scaling-stroke" />
          <rect v-else :x="item.bounds.min[0]" :y="item.bounds.min[1]" :width="item.bounds.max[0] - item.bounds.min[0]"
            :height="item.bounds.max[1] - item.bounds.min[1]" stroke-dasharray="6 4" vector-effect="non-scaling-stroke" />
          <text v-if="ratio && (item.bounds.max[0] - item.bounds.min[0]) * ratio > 28"
            :transform="'translate(' + item.seed.join(' ') + ') scale(1 -1)'" text-anchor="middle" dominant-baseline="middle"
            :font-size="14 / ratio" fill-opacity="1" stroke="white" :stroke-width="3 / ratio" paint-order="stroke">{{ i + 1 }}</text>
        </g>
      </g>
    </svg>
    <section class="panel" :class="{ compact }" aria-label="批量房间识别">
      <header>
        <strong>批量识别</strong>
        <button @click="compact = !compact">{{ compact ? '展开清单' : '收起' }}</button>
        <button @click="emit('close')">返回列表</button>
      </header>
      <template v-if="!compact">
        <select v-if="groups.length" v-model="groupId" :disabled="!!progress" aria-label="批量目标分组">
          <option :value="undefined" disabled>选择楼层、区域和方案</option>
          <option v-for="g in groups" :key="g.id" :value="g.id">{{ g.floor }} · {{ g.zone }} · {{ g.scheme }}</option>
        </select>
        <p v-else>未指定楼层 · 默认区域 · 方案 A</p>
        <p v-if="!unit || unit === 'custom' && !calibration">请先选择图纸单位或标定直线。</p>
        <button v-if="target?.basis" :disabled="!!progress" @click="emit('basis', target.basis)">使用分组标定 · {{ target.basis.unit }}</button>
        <p v-if="planLoading" role="status">正在识别独立平面…</p>
        <p v-if="planError" role="alert">{{ planError }} <button @click="retry++">重试分区</button></p>
        <p v-if="plans?.limited" role="alert">平面分区受图元复杂度限制，请框选核对。</p>
        <p v-if="plans && !regions.length && !plans.limited">缺少独立平面的墙线依据，请手动框选。</p>
        <div v-if="regions.length" class="plans">
          <div class="summary">
            <strong>自动分区 · {{ regions.length }} 个平面</strong>
            <button :disabled="!!progress" @click="focusPlan(-1)">查看全部平面</button>
          </div>
          <select :value="planIndex" :disabled="!!progress" aria-label="选择图上平面"
            @change="focusPlan(Number(($event.target as HTMLSelectElement).value))">
            <option :value="-1">按底图编号选择平面</option>
            <option v-for="(region, i) in regions" :key="i" :value="i">
              {{ i + 1 }} · {{ region.confirmed_title || region.title || region.examples.slice(0, 2).join('、') || '未标图名' }}
              {{ region.confirmed_title ? '（已确认）' : region.title_issue ? '（' + issueNames[region.title_issue] + '）' : '' }}
            </option>
          </select>
          <p v-if="reviewPending.length" class="warning">图名待核对 {{ reviewPending.length }} 处<span v-if="reviewPending.some(r => r.title_issue === 'DUPLICATE')">同名平面已分别保留，请核对原图标注。</span></p>
          <template v-if="selectedPlan">
            <PlanTitleReview :region="selectedPlan" :disabled="disabled || !!progress" @confirm="confirmTitle" @fit="emit('fit', $event)" />
            <p v-if="titleError" role="alert">{{ titleError }} <button @click="reset(); retry++">刷新分区</button></p>
            <p>房名线索 {{ selectedPlan.label_count }} 处<span v-if="selectedPlan.examples.length"> {{ selectedPlan.examples.join('、') }}</span></p>
            <div class="actions">
              <button :disabled="!!progress" @click="focusPlan(planIndex)">查看范围</button>
              <button class="primary" :disabled="!ready" @click="scan('plan')">识别此平面</button>
            </div>
          </template>
          <p v-else>图名仅作参考，请核对上方目标分组。</p>
        </div>
        <div class="actions">
          <button :disabled="!!progress" @click="reset(); planIndex = -1; emit('select')">框选范围</button>
          <button :disabled="!ready || !selection" @click="scan('selection')">识别选区</button>
          <button class="primary" :disabled="!ready" @click="scan('all')">识别整图</button>
        </div>
        <p v-if="progress" role="status">{{ progress }}</p>
        <p v-if="error" role="alert">{{ error }}</p>
        <template v-if="result">
          <div class="summary">
            {{ mode === 'all' ? '整图' : mode === 'plan' ? '平面 ' + (planIndex + 1) : '选区' }} · 跳过已确认 {{ result.existing_count }} 间
            <button @click="emit('fit', result.selection)">查看全区</button>
          </div>
          <p v-if="result.truncated" role="alert">部分区域超过分析上限，请缩小范围后重试。</p>
          <p v-if="pending && issues.length">疑点可能来自原图标注、设计或识别偏差，请对照原图核实。</p>
          <p v-if="pending && pointCount > issues.length" class="evidence">
            {{ pointCount }} 个定位点合并为 {{ issues.length }} 个复核区域，可切换原始定位点。
          </p>
          <div class="tabs">
            <button :aria-pressed="!pending" @click="pending = false">候选 {{ candidates.length }}</button>
            <button :aria-pressed="pending" @click="pending = true">待复核 {{ issues.length }}</button>
          </div>
          <p v-if="!visible.length">{{ pending ? '暂无待复核区域。' : '没有新增候选，请查看待复核区域或调整范围。' }}</p>
          <article v-for="({ item, members, index }, i) in visible" :key="i" :class="{ active: active === item }">
            <div>
              <strong>{{ i + 1 }} · {{ item.name || (item.reason ? '未确认区域' : '未命名房间') }}</strong>
              <label v-if="members.length > 1" class="points">
                同一区域 · {{ members.length }} 个定位点
                <select aria-label="选择复核定位点" :value="choices[index] ?? 0" :disabled="!!progress"
                  @change="choosePoint(index, members, $event)">
                  <option v-for="(point, n) in members" :key="n" :value="n">
                    {{ n + 1 }} · {{ point.seed.map(v => +v.toFixed(3)).join(', ') }}
                  </option>
                </select>
              </label>
              <span v-if="item.area_mm2 != null">{{ (item.area_mm2 / 1e6).toFixed(2) }} m²</span>
              <span v-if="item.label_hints?.length">房名待核 · {{ item.label_hints.join('、') }}</span>
              <span v-if="item.checks?.length" class="evidence">请核对{{ item.checks.map(code => evidence[code] || '边界').join('、') }}</span>
              <template v-for="ring in targetsFor(item)" :key="ring.source">
                <button class="ring-target" @click="locate(item, ring.bounds)">
                  定位内环 {{ ring.source }} · {{ Math.round(ring.size_mm[0]) }} × {{ Math.round(ring.size_mm[1]) }} mm
                </button>
                <RoomVisionReview :project-id="projectId" :file-id="fileId" :source="ring.source"
                  :scope="{ ...basis, point: item.seed }" :group="target" :disabled="!ready || suspended" @inspect="review(item, $event)" />
              </template>
              <small v-if="item.reason">{{ reasons[item.reason] || '需要人工复核' }}</small>
            </div>
            <button @click="locate(item)">定位</button>
            <button v-if="item.reason !== 'ROOM_TOO_DENSE'" :disabled="!ready" @click="review(item)">校正</button>
          </article>
        </template>
        <p v-else-if="!progress">仅预览完整落入范围的房间，跳过同楼层、同方案内已确认的轮廓。逐间校正并确认后才会保存。</p>
      </template>
    </section>
  </template>
</template>

<style scoped>
.batch-map { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; font-weight: 700; }
.marker text { pointer-events: none; }
.warning { color: #b94b19; }
.marker { pointer-events: auto; cursor: pointer; }
.plans { border-block: 1px solid var(--line); margin-top: 8px; padding: 6px 0; }
.plans select { margin-top: 6px; }
.plans p { font-size: 12px; }
.plans .actions { margin-bottom: 2px; }
.panel {
  position: absolute; right: 8px; top: 8px; width: min(352px, calc(100% - 16px)); max-height: calc(100% - 16px);
  background: var(--surface); color: var(--ink); padding: 0 14px 12px; border-radius: 8px; overflow: auto;
  box-shadow: 0 3px 16px #29292326; font-size: 13px; line-height: 1.55;
}
.panel.compact { width: fit-content; padding-bottom: 0; }
header, .summary, .actions, .tabs, article { display: flex; align-items: center; gap: 8px; }
header { position: sticky; top: 0; background: var(--surface); padding: 10px 0; }
header strong { flex: 1; font-size: 14px; }
button, select { border-radius: 5px; padding: 6px 9px; color: inherit; font-size: 12px; background: var(--wash); cursor: pointer; }
select { width: 100%; }
button { white-space: nowrap; }
button.ring-target { display: block; margin: 5px 0; max-width: 100%; white-space: normal; overflow-wrap: anywhere; text-align: left; }
button:disabled { opacity: .5; cursor: default; }
button.primary, .tabs button[aria-pressed=true] { background: var(--accent); color: white; }
button:hover:not(:disabled) { background: var(--tint); color: var(--accent); }
.actions { flex-wrap: wrap; margin: 10px 0; }
.summary { justify-content: space-between; }
.tabs { margin: 9px 0; }
.tabs button { flex: 1; }
article { border-top: 1px solid var(--line); padding: 10px 0; }
article.active { background: var(--tint); }
article div { flex: 1; min-width: 0; overflow-wrap: anywhere; }
span, small { display: block; }
.evidence { color: var(--green); font-size: 12px; }
.points { display: block; margin: 5px 0; font-size: 12px; }
small, [role=alert] { color: #b94b19; font-size: 12px; }
p { margin: 6px 0; }
</style>
