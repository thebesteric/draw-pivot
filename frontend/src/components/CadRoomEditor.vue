<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { errorMessage } from '../api'
import { roomApi, type BoundaryIssue, type Calibration, type RoomResult, type RoomScope, type RoomShape, type RoomDetail, type DrawingGroup } from '../api/room'
import type { Bounds, Point } from '../types/cad'
import RoomOverlay from './RoomOverlay.vue'
import RoomWallPicker from './RoomWallPicker.vue'

const props = defineProps<{
  roomId?: string
  groups: DrawingGroup[]
  initialGroup?: string
  initialResult?: RoomResult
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
const emit = defineEmits<{ close: []; saved: [value: RoomDetail]; basis: [value: NonNullable<DrawingGroup["basis"]>]; select: []; point: []; restore: [result: RoomResult]; fit: [bounds: Bounds] }>()
const abort = new AbortController()
const api = roomApi(props.projectId, props.fileId, abort.signal)
const state = ref<RoomDetail>()
const groupId = ref(props.initialGroup ?? '')
const targetGroup = computed(() => props.groups.find(g => g.id === groupId.value))
const result = ref<RoomResult>()
// 失败的点选只提供复核资料，不能据此覆盖原选区、校正稿或更新目标。
const review = ref<RoomResult>()
const focus = ref<BoundaryIssue>()
const pickingWall = ref(false)
const selectedSource = ref<string>()
const shape = ref<RoomShape>({ name: '', boundary: [], openings: [] })
const busy = ref(false)
const error = ref('')
const message = ref('')
const compact = ref(false)
const tracing = ref(false)
const walls = ref(false)
const corner = ref(0)
const editable = computed(() => props.writable && (!props.roomId || !!state.value))
/** 只允许在产生候选的选区、单位及标定依据下保存，防止不同设备的草稿混用。 */
function sameScope(scope: RoomScope) {
  return !!props.selection && scope.unit === (props.unit || null)
    && scope.selection.min.every((n, i) => n === props.selection!.min[i])
    && scope.selection.max.every((n, i) => n === props.selection!.max[i])
    && (props.unit !== 'custom' || (scope.calibration?.entity_id === props.calibration?.entity_id
      && scope.calibration?.length_mm === props.calibration?.length_mm))
}
const current = computed(() => !!result.value && sameScope(result.value.scope))
// 范围或单位变化时立即结束描边，不能让旧轮廓遮住新选区。
watch(current, matches => {
  if (!matches) {
    tracing.value = false
    compact.value = false
  }
})
const changed = computed(() => JSON.stringify(result.value?.shape) !== JSON.stringify(shape.value))
const exclusionsChanged = computed(() => JSON.stringify(result.value?.scope.excluded_sources ?? [])
  !== JSON.stringify(state.value?.result.scope.excluded_sources ?? []))
const dirty = computed(() => !!result.value && (changed.value || exclusionsChanged.value || (!!state.value
  && (state.value.group_id !== groupId.value || state.value.result !== result.value))))
const points = computed(() => shape.value.boundary)
const unitScale = computed(() => result.value?.to_mm?.[0])
const inspected = computed(() => review.value ?? (current.value ? result.value : undefined))
const exclusions = computed(() => inspected.value?.scope.excluded_sources ?? [])
const sourceWalls = computed(() => [...(inspected.value?.walls ?? []), ...(inspected.value?.excluded_walls ?? [])])
const wallSources = computed(() => new Set(inspected.value?.walls.map(wall => wall.source)))
const selectedWalls = computed(() => sourceWalls.value.filter(wall => wall.source === selectedSource.value))
const issueLabels: Record<BoundaryIssue['code'], string> = {
  INNER_RING: '内部闭环，请核实是否为墙体或柱子',
  PARTITION: '内部墙段未闭合，请核对房间分隔',
  LABELS: '存在多个房名，请缩小范围',
  GAP: '疑似墙线缺口，请核对门窗或描边',
  ENDPOINT: '悬空端点，请核对相邻墙线',
  SWING: '按门扇推断门洞，请核对宽度',
  GLAZING: '按同块连续窗框线补全，请核对窗宽',
  SEAM: '已连接共线微缝，请核对两端墙线',
  COLUMN: '按相接柱边闭合，请核对柱位及净面积',
  FRAME: '按同一图块的边框与开启弧补全，请核对洞口',
  REVEAL: '按对侧洞口和两条侧壁补全，请核对内侧边界和洞宽',
  JUNCTION: '已对齐微小接缝，请核对墙角',
  CONFLICT: '门窗证据不匹配，请手动核对',
}

/** 定位仅调整视野，极短的接缝保留周边墙线作为参照。 */
function locate(issue: BoundaryIssue) {
  selectedSource.value = undefined
  focus.value = issue
  fitSource(issue.bounds)
}

/** 在选定证据四周留出对照空间，缩放不改动分析范围。 */
function fitSource({ min, max }: Bounds) {
  const scale = inspected.value?.to_mm?.[0]
  const context = scale ? 350 / scale : Math.max(props.view[2] * 0.04, Number.EPSILON)
  const pad = Math.max(context, (max[0] - min[0]) / 2, (max[1] - min[1]) / 2)
  emit('fit', { min: [min[0] - pad, min[1] - pad], max: [max[0] + pad, max[1] + pad] })
}

/** 排除、恢复都按完整实例核对，单击本身不改变计算结果。 */
function inspectSource(source: string) {
  pickingWall.value = false
  focus.value = undefined
  selectedSource.value = source
  const vertices = selectedWalls.value.flatMap(wall => [wall.start, wall.end])
  if (!vertices.length) return
  const xs = vertices.map(p => p[0])
  const ys = vertices.map(p => p[1])
  fitSource({ min: [Math.min(...xs), Math.min(...ys)], max: [Math.max(...xs), Math.max(...ys)] })
}

/** 切换候选或退出查看时解除选取，防止旧实例被带入另一房间。 */
function clearSource() {
  pickingWall.value = false
  selectedSource.value = undefined
  focus.value = undefined
}
watch(inspected, clearSource)

/** 保留同一版主图的原始点击点或框选范围，提交清单后才替换草稿。 */
function reanalyze(value: RoomResult, sources: string[]) {
  if (busy.value || !editable.value || inspected.value !== value) return
  const { sha256, seed, unit, calibration } = value.scope
  const selection = props.selection
  const original = props.calibration
  const fromReview = !!review.value
  return request(async () => {
    const next = seed
      ? await api.recognizePoint({ sha256, point: seed, unit, calibration, excluded_sources: sources })
      : await api.recognize({ ...value.scope, excluded_sources: sources })
    // 等待期间若更换标定、选区或主图，不能覆盖新范围及已有校正。
    if (abort.signal.aborted || !editable.value || selection !== props.selection || original !== props.calibration
      || (props.unit || null) !== unit || props.sha256 !== sha256) return
    if (fromReview && !next.shape.boundary.length) {
      review.value = next
      emit('fit', next.scope.selection)
      error.value = '仍未形成可靠边界，请继续核对图元。' + (result.value ? '已保留原草稿。' : '')
      return
    }
    // 重选房间前保护整个草稿。同一房间仅重算几何，继续使用手填房名。
    const changesGeometry = JSON.stringify({ ...shape.value, name: value.shape.name }) !== JSON.stringify(value.shape)
    if ((fromReview || changesGeometry) && !discard()) return
    const manualName = !fromReview && (shape.value.name !== value.shape.name || !value.name_source) ? shape.value.name : undefined
    apply(next)
    if (manualName) shape.value.name = manualName
    emit('restore', next)
  }, true)
}

/** 每次只切换用户选中的完整实例，恢复时仍由服务端从原件重新提取。 */
function toggleSource() {
  const value = inspected.value
  const source = selectedSource.value
  if (!value || !source || !selectedWalls.value.length) return
  const sources = exclusions.value.includes(source)
    ? exclusions.value.filter(key => key !== source)
    : [...exclusions.value, source]
  return reanalyze(value, sources)
}

/** 仅在用户主动选择并确认放弃修改后，才将搜索范围用于手工校正。 */
function traceReview() {
  const value = review.value
  if (!value || !editable.value || !discard()) return
  apply(value)
  emit('restore', value)
  trace()
}

/** 换选区或标定后，旧问题位置不能再用于新范围的校正。 */
watch(() => [props.selection, props.unit, props.calibration], () => {
  review.value = undefined
  focus.value = undefined
  error.value = ''
})

const notices: Record<string, string> = {
  BOUNDARY_CONFLICT: '选区内有内部闭环或未闭合的隔墙，请定位核对后手动描边。',
  POINT_ON_WALL: '点击位置在墙线或门窗洞口上，请向房间内部移动后再点选。',
  POINT_TOO_SMALL: '该区域过窄或过小，可能是墙带或构件。请换个位置点选，或框选核对。',
  POINT_TOO_LARGE: '该轮廓可能是整层外框。请框选单个房间核对。',
  POINT_CONFLICT: '区域内有隔墙、内环或多个房名，无法确定单个房间。请框选核对。',
  POINT_NO_WALLS: '附近没有识别到可用的直墙。请检查墙体图层，或框选后手动描边。',
  POINT_SEARCH_LIMIT: '已向四周搜索 24 米，未找到可靠的闭合边界。请框选房间后检查墙线或手动描边。',
  OPEN_BOUNDARY: '未识别到包围选区中心的闭合房间。请调整选区，或手动描边。',
  UNKNOWN_UNIT: '单位待确认。请在底部选择源图单位，或点选直线标定后重新识别。',
  NO_NAME: '没有识别到房名，请补充。',
  MULTIPLE_NAMES: '有多处房名候选，请核对名称。',
  COMPLEX_BOUNDARY: '轮廓超过 128 个顶点，请缩小选区或手动描边。',
  WALL_GAP_CLOSED: '选区内已连接不超过 1 mm 的共线墙缝，请核对边界。',
  CURVED_WALL: '选区包含曲墙，自动识别仅使用直墙。',
  OPENING_LIMIT: '洞口数量超过上限，请缩小选区。',
}

/** 仅用于拖动时的草稿估算，最终面积由服务端校验轮廓后计算。 */
const area = computed(() => {
  const scale = unitScale.value
  if (!scale || !current.value || points.value.length < 3 || tracing.value) return '待确认'
  let twice = 0
  const [x, y] = points.value[0]
  points.value.forEach(([a, b], i) => {
    const [u, v] = points.value[(i + 1) % points.value.length]
    twice += (a - x) * (v - y) - (u - x) * (b - y)
  })
  const square = changed.value ? Math.abs(twice) * scale ** 2 / 2 : result.value?.area_mm2
  return square && Number.isFinite(square) ? (square / 1e6).toFixed(2) + ' m²' : '待确认'
})

/** 洞口的实际宽度取自当前校正后的墙边。 */
function length(edge: number) {
  const a = points.value[edge]
  const b = points.value[(edge + 1) % points.value.length]
  return a && b && unitScale.value ? Math.hypot(a[0] - b[0], a[1] - b[1]) * unitScale.value : 0
}

/** 保持服务器证据不可变，表单单独保留一份可撤销的校正副本。 */
function apply(value: RoomResult) {
  review.value = undefined
  focus.value = undefined
  result.value = value
  shape.value = JSON.parse(JSON.stringify(value.shape))
  corner.value = 0
  tracing.value = false
  message.value = ''
  error.value = ''
}

/** 串行请求，避免旧候选覆盖刚保存的版本。 */
async function request(task: () => Promise<void>, keepReview = false) {
  if (busy.value) return
  busy.value = true
  if (!keepReview) {
    review.value = undefined
    clearSource()
  }
  error.value = ''
  message.value = ''
  try {
    await task()
  } catch (cause) {
    if (!abort.signal.aborted) error.value = errorMessage(cause)
  } finally {
    busy.value = false
  }
}

/** 重新载入时只替换指定编号的草稿，绝不通过文件编号选择其他房间。 */
function load(force = false) {
  const id = state.value?.id ?? props.roomId
  if (!id || (force && !discard())) return
  return request(async () => {
    const value = await api.read(id)
    if (abort.signal.aborted) return
    if (value.result.scope.sha256 !== props.sha256) {
      error.value = '当前底图版本已改变，请刷新预览。'
      return
    }
    state.value = value
    groupId.value = value.group_id
    apply(value.result)
    emit('restore', value.result)
    message.value = '已载入确认版本 V' + value.version
  })
}

/** 未标定时保留原有框选入口，避免按错误比例搜索相邻空间。 */
function startPoint() {
  if (!props.unit || (props.unit === 'custom' && !props.calibration)) {
    error.value = '点选前请在底部选择源图单位或标定直线，也可先框选房间。'
    return
  }
  emit('point')
}

/** 仅在找到可靠候选并获准替换草稿时更新选区，点选失败或取消时保持原视野。 */
function recognizePoint(point: Point) {
  if (!editable.value || busy.value) return
  const unit = props.unit
  const calibration = unit === 'custom' ? props.calibration ?? null : null
  return request(async () => {
    const value = await api.recognizePoint({ sha256: props.sha256, point, unit, calibration })
    if (abort.signal.aborted || !editable.value) return
    if (props.unit !== unit || (unit === 'custom' && props.calibration !== calibration)) {
      error.value = '标定已改变，请重新点选。'
      return
    }
    if (!value.shape.boundary.length) {
      if (value.issues?.length) review.value = value
      const reason = value.notices.find(code => code.startsWith('POINT_') || code === 'COMPLEX_BOUNDARY')
      error.value = (notices[reason ?? ''] ?? '未找到可靠的房间，请改用框选。') + (result.value ? '已保留原草稿。' : '')
      return
    }
    if (!discard()) return
    apply(value)
    emit('restore', value)
  })
}

/** 复查点选结果时沿用原点击点，另行框选后按新范围分析。 */
function recognize() {
  if (!props.selection || !editable.value) return
  if (current.value && result.value && !review.value) {
    return reanalyze(result.value, result.value.scope.excluded_sources ?? [])
  }
  if (!discard()) return
  if (props.unit === 'custom' && !props.calibration) {
    error.value = '旧标定缺少直线依据，请重新标定。'
    return
  }
  const scope: RoomScope = {
    sha256: props.sha256, selection: props.selection, unit: props.unit || null,
    calibration: props.unit === 'custom' ? props.calibration ?? null : null,
  }
  return request(async () => {
    const value = await api.recognize(scope)
    if (abort.signal.aborted) return
    apply(value)
    emit('fit', scope.selection)
  })
}

/** 每次确认都重新检查重叠房间的编号和版本。关闭提示保留草稿，禁止自动覆盖新变化。 */
function save() {
  if (!result.value || !current.value || !editable.value || review.value) return
  const scope = result.value.scope
  const group = targetGroup.value
  return request(async () => {
    let change = await api.confirm(scope, shape.value, state.value, group)
    if (!change.saved && change.overlaps.length && !abort.signal.aborted) {
      const names = change.overlaps.slice(0, 8).map(item => '「' + item.name + '」 ' + (item.area_mm2 / 1e6).toFixed(3) + ' m²')
      if (!window.confirm('与同层同方案的 ' + change.overlaps.length + ' 个房间重叠。\n' + names.join('\n')
        + '\n面积合计会重复计算重叠部分。仍要保存吗？')) return
      const confirmed = Object.fromEntries(change.overlaps.map(item => [item.id, item.version]))
      change = await api.confirm(scope, shape.value, state.value, group, confirmed)
    }
    if (abort.signal.aborted) return
    if (!change.saved) {
      error.value = '重叠房间已变化，请重新核对后保存。'
      return
    }
    state.value = change.saved
    groupId.value = change.saved.group_id
    apply(change.saved.result)
    message.value = '已确认保存 V' + change.saved.version
    emit('saved', change.saved)
  })
}

/** 防止主动重识别或关闭时意外覆盖人工修改。 */
function discard() {
  return !dirty.value || window.confirm('放弃未保存的房间校正？')
}

/** 退出叠图模式，保留原有选区和比例。 */
function close() {
  if (pickingWall.value) { clearSource(); return false }
  if (busy.value || !discard()) return false
  emit('close')
  return true
}
defineExpose({ close, recognizePoint })

/** 拖动或描边只修改当前草稿。 */
function change(index: number, point: Point) {
  if (!editable.value || busy.value || index >= 128) return
  points.value[index] = point
  corner.value = index
  message.value = ''
}

/** 重画会使原来的边索引失效，需要重新确认洞口。 */
function trace() {
  if (points.value.length && !window.confirm('重新描边会清空当前顶点和洞口，可通过还原撤销。')) return
  shape.value.boundary = []
  shape.value.openings = []
  corner.value = 0
  tracing.value = true
  compact.value = true
  message.value = ''
}

/** 修改洞口距离时保留真实墙边比例，避免角点调整后洞口脱离边界。 */
function distance(index: number, field: 'start' | 'end', event: Event) {
  const opening = shape.value.openings[index]
  const value = (event.target as HTMLInputElement).valueAsNumber
  const wallLength = length(opening.edge)
  if (wallLength && Number.isFinite(value)) opening[field] = value / wallLength
  else (event.target as HTMLInputElement).value = String(+(opening[field] * wallLength).toFixed(2))
}

onMounted(() => {
  // 批量入口只创建独立草稿，失败的点击也可在此查看原始墙段、排除图元或手动描边。
  if (props.initialResult && !props.roomId) {
    apply(props.initialResult)
    emit('restore', props.initialResult)
  } else load()
})
onBeforeUnmount(() => abort.abort())
</script>

<template>
  <RoomOverlay v-if="result && current && !picking" :result="result" :shape="shape" :ratio="ratio" :view="view"
    :editable="editable && !busy && !pickingWall" :tracing="tracing" :walls="walls" :corner="corner"
    @change="change" @select="corner = $event" />
  <svg v-if="focus && !picking && !tracing" class="issue-overlay" aria-label="边界复核位置" :viewBox="view.join(' ')">
    <g transform="scale(1 -1)" stroke="#c03456" fill="none">
      <rect :x="focus.bounds.min[0]" :y="focus.bounds.min[1]" :width="focus.bounds.max[0] - focus.bounds.min[0]"
        :height="focus.bounds.max[1] - focus.bounds.min[1]" stroke-width="3" stroke-dasharray="7 4" vector-effect="non-scaling-stroke" />
      <line v-if="focus.bounds.min[0] === focus.bounds.max[0] || focus.bounds.min[1] === focus.bounds.max[1]"
        :x1="focus.bounds.min[0]" :y1="focus.bounds.min[1]" :x2="focus.bounds.max[0]" :y2="focus.bounds.max[1]"
        stroke-width="4" stroke-dasharray="7 4" vector-effect="non-scaling-stroke" />
      <circle v-for="(point, i) in [focus.bounds.min, focus.bounds.max]" :key="i" :cx="point[0]" :cy="point[1]"
        :r="6 / (ratio || 1)" stroke-width="2" vector-effect="non-scaling-stroke" />
    </g>
  </svg>
  <RoomWallPicker v-if="inspected && !picking && !tracing && (pickingWall || selectedSource)"
    :view="view" :walls="pickingWall ? inspected.walls : sourceWalls" :selected="selectedSource" :picking="pickingWall"
    @select="inspectSource" @cancel="clearSource" />
  <section v-if="!picking && !pickingWall" class="room-panel" aria-label="单房间识别与校正" :class="{ compact }">
    <div class="bar">
      <strong>{{ tracing ? '依次点选墙角' : compact ? (shape.name || '房间') + ' · ' + area : state ? editable ? '编辑房间' : '查看房间' : '新增房间' }}</strong>
      <template v-if="tracing">
        <button :disabled="!points.length" @click="points.pop()">撤回</button>
        <button :disabled="points.length < 3" @click="tracing = false; compact = false; corner = 0">闭合</button>
        <button @click="apply(result!); compact = false">取消</button>
      </template>
      <template v-else>
        <button @click="compact = !compact">{{ compact ? '展开校正' : '收起' }}</button>
        <button :aria-label="initialResult ? '返回批量识别' : '返回房间列表'" :disabled="busy" @click="close">{{ initialResult ? '返回清单' : '返回列表' }}</button>
      </template>
    </div>
    <template v-if="!compact">
      <p v-if="busy" role="status">正在处理房间数据…</p>
      <p v-if="error" class="warning" role="alert">{{ error }}</p>
      <div v-if="inspected && (review || inspected.issues?.length)" class="issues">
        <strong>{{ review ? '本次点选待核对' : '原图复核' }}</strong>
        <div v-for="(issue, i) in inspected.issues" :key="i" class="issue">
          <span>{{ issueLabels[issue.code] }}<template v-if="issue.label"> · {{ issue.label }}</template><template v-if="issue.width_mm != null"> · {{ +issue.width_mm.toPrecision(5) }} mm</template></span>
          <button :disabled="busy" @click="locate(issue)">定位</button>
          <small v-if="issue.sources.length">图元 {{ issue.sources.join('、') }}</small>
          <div v-if="editable && (issue.code === 'INNER_RING' || issue.code === 'PARTITION')" class="source-actions">
            <button v-for="key in issue.sources.filter(source => wallSources.has(source))" :key="key"
              :disabled="busy" @click="inspectSource(key)">核对并排除 {{ key }}</button>
          </div>
        </div>
        <div class="actions">
          <button v-if="focus" @click="focus = undefined; emit('fit', inspected.scope.selection)">查看全区</button>
          <button v-if="review && editable" :disabled="busy" @click="traceReview">在此范围手动描边</button>
          <button v-if="review" :disabled="busy" @click="review = undefined; focus = undefined; error = ''; selection && emit('fit', selection)">关闭复核</button>
        </div>
      </div>
      <div v-if="inspected && (editable && inspected.walls.length || exclusions.length)" class="exclusions">
        <div class="line">
          <strong>误分层图元 · 已排除 {{ exclusions.length }}</strong>
          <button v-if="editable && inspected.walls.length" :disabled="busy" @click="clearSource(); pickingWall = true">图上选取</button>
        </div>
        <p v-if="!selectedSource && editable">选择误画成墙线的家具等图元。排除仅影响本房间，保存前可恢复。</p>
        <div v-if="exclusions.length" class="source-actions">
          <button v-for="key in exclusions" :key="key" :disabled="busy" @click="inspectSource(key)">已排除 {{ key }}</button>
        </div>
        <div v-if="selectedSource" class="source-review">
          <strong>图元 {{ selectedSource }} · {{ selectedWalls.length }} 段</strong>
          <p>红色高亮为本次范围内的整条图元。请核对是否包含真实墙体、柱子或隔断。</p>
          <p v-if="exclusions.length >= 32 && !exclusions.includes(selectedSource)" class="warning">最多排除 32 个图元，请先恢复部分图元。</p>
          <div class="actions">
            <button v-if="editable" class="primary" :disabled="busy || (exclusions.length >= 32 && !exclusions.includes(selectedSource))"
              @click="toggleSource">{{ exclusions.includes(selectedSource) ? '恢复并重新识别' : '排除并重新识别' }}</button>
            <button :disabled="busy" @click="clearSource(); emit('fit', inspected.scope.selection)">返回全区</button>
          </div>
        </div>
      </div>
      <p v-if="!state && roomId && !busy"><button @click="load()">重新读取</button></p>
      <p v-if="state && !editable">只读模式 · 已确认 V{{ state.version }}</p>
      <label v-if="groups.length" class="line">分组
        <select v-model="groupId" aria-label="房间分组" :disabled="busy || !editable">
          <option disabled value="">请选择楼层、区域和方案</option>
          <option v-for="g in groups" :key="g.id" :value="g.id">{{ g.floor }} · {{ g.zone }} · {{ g.scheme }}</option>
        </select>
      </label>
      <p v-else>首次保存将建立「未指定楼层 · 默认区域 · 方案 A」。</p>
      <div v-if="targetGroup?.basis && editable" class="actions">
        <small>分组比例 1 单位 = {{ +targetGroup.basis.to_mm[0].toPrecision(8) }} mm</small>
        <button :disabled="busy" @click="emit('basis', targetGroup.basis)">使用分组标定</button>
      </div>
      <div class="actions">
        <button v-if="state" :disabled="busy" @click="load(true)">载入已确认</button>
        <template v-if="editable">
          <button :disabled="busy" @click="startPoint">点选房间</button>
          <button :disabled="busy" @click="discard() && emit('select')">{{ selection ? '重新框选' : '框选房间' }}</button>
          <button class="primary" :disabled="!selection || busy || !!review" @click="recognize">{{ result ? '重新识别' : '开始识别' }}</button>
        </template>
      </div>
      <p v-if="state && editable">保存将更新「{{ state.result.shape.name }}」。要添加其他房间，请返回列表点「新增房间」。</p>
      <p v-if="!result && editable">点选室内自动搜索边界，也可框选四周墙线和门窗。使用源图默认可见图层。</p>
      <p v-if="result && !current" class="warning">范围或单位已改变，请重新识别或载入已确认版本。</p>
      <template v-if="result && current">
        <div class="summary">
          <span>{{ changed ? '估算净面积' : result === state?.result ? '已确认净面积' : '候选净面积' }}</span>
          <strong>{{ area }}</strong>
        </div>
        <p v-if="message && !dirty" role="status" class="success">{{ message }}</p>
        <template v-for="notice in result.notices" :key="notice">
          <p v-if="!(notice === 'OPEN_BOUNDARY' && points.length >= 3 || notice === 'NO_NAME' && shape.name)" class="warning">{{ notices[notice] }}</p>
        </template>
        <p>绿色边界 · 橙色门洞 · 蓝色窗洞</p>
        <label><input v-model="walls" type="checkbox" /> 显示墙线（{{ result.walls.length }} 段）</label>
        <fieldset :disabled="busy || !editable">
          <label class="line">房名 <input v-model="shape.name" aria-label="房间名称" maxlength="120" placeholder="请输入房名" /></label>
          <details>
            <summary>边界校正 · {{ points.length }} 个顶点</summary>
            <p>收起面板可拖动白色顶点。坐标沿用源图单位。</p>
            <div v-if="points.length" class="line">
              <select v-model.number="corner" aria-label="选择顶点">
                <option v-for="(_, i) in points" :key="i" :value="i">点 {{ i + 1 }}</option>
              </select>
              <input v-model.number="points[corner][0]" type="number" aria-label="顶点 X" />
              <input v-model.number="points[corner][1]" type="number" aria-label="顶点 Y" />
            </div>
          </details>
          <div v-if="editable" class="actions">
            <button @click="trace">手动描边</button>
            <button :disabled="!changed" @click="apply(result)">还原校正</button>
          </div>
          <details open>
            <summary>门窗洞口 · {{ shape.openings.length }}</summary>
            <p v-if="shape.openings.length">从起点到下一顶点，输入起止距离（毫米）。</p>
            <div v-for="(o, i) in shape.openings" :key="i" class="opening">
              <div class="line">
                <select v-model="o.kind" aria-label="洞口类型"><option value="door">门</option><option value="window">窗</option></select>
                <select v-model.number="o.edge" aria-label="洞口所在边">
                  <option v-for="(_, edge) in points" :key="edge" :value="edge">{{ edge + 1 }} → {{ (edge + 1) % points.length + 1 }}</option>
                </select>
                <button @click="shape.openings.splice(i, 1)">删除</button>
              </div>
              <div v-if="unitScale" class="line">
                <input type="number" aria-label="洞口起点" :value="+(length(o.edge) * o.start).toFixed(2)" @change="distance(i, 'start', $event)" />
                <input type="number" aria-label="洞口终点" :value="+(length(o.edge) * o.end).toFixed(2)" @change="distance(i, 'end', $event)" />
                <span>{{ +((o.end - o.start) * length(o.edge)).toFixed(2) }} mm</span>
              </div>
            </div>
            <button v-if="editable && unitScale" :disabled="points.length < 3 || shape.openings.length >= 64"
              @click="shape.openings.push({ kind: 'door', edge: 0, start: 0.25, end: 0.5 })">添加洞口</button>
          </details>
        </fieldset>
        <details>
          <summary>来源依据</summary>
          <p v-if="result.scope.seed">原始点选坐标 · {{ result.scope.seed.map(n => +n.toFixed(3)).join('，') }}</p>
          <p>房名 · {{ result.name_source ?? '人工填写或待核实' }}</p>
          <p v-for="(refs, i) in result.edge_sources" :key="'w' + i">边 {{ i + 1 }} · {{ refs.join('、') || '人工校正' }}</p>
          <p v-for="(refs, i) in result.opening_sources" :key="'o' + i">洞口 {{ i + 1 }} · {{ refs.join('、') || '人工校正' }}</p>
          <p v-if="changed">以上为校正前的来源，保存后将重新匹配。</p>
        </details>
        <button v-if="editable" class="primary save" :disabled="busy || !!review || (groups.length > 0 && !targetGroup) || !shape.name.trim() || area === '待确认'" @click="save">确认保存</button>
      </template>
    </template>
  </section>
</template>

<style scoped>
.issue-overlay { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
.issues { margin-block: 10px; padding: 9px; border-left: 3px solid #c03456; background: var(--wash); }
.issue { display: grid; grid-template-columns: minmax(0, 1fr) auto; gap: 4px 10px; align-items: center; margin-top: 8px; }
.issue small { grid-column: 1 / -1; overflow-wrap: anywhere; }

.exclusions { border-block: 1px solid var(--line); padding-block: 6px; margin-block: 8px; }
.exclusions .line { justify-content: space-between; }
.source-actions { grid-column: 1 / -1; display: flex; flex-wrap: wrap; gap: 6px; }
.room-panel .source-actions button { white-space: normal; overflow-wrap: anywhere; max-width: 100%; }
.source-review { margin-top: 8px; padding: 9px; border-radius: 5px; background: var(--wash); }
.source-review strong { color: #ba3454; }
.room-panel {
  position: absolute; top: 8px; right: 8px; max-height: calc(100% - 16px); width: min(340px, calc(100% - 16px));
  color: var(--ink); background: var(--surface); padding: 0 14px 12px; border-radius: 8px;
  overflow: auto; box-shadow: 0 3px 16px #29292326; font-size: 13px; line-height: 1.55; overflow-wrap: anywhere;
}
.compact { padding-bottom: 0; width: fit-content; max-width: calc(100% - 16px); }
.bar, .line, .actions, .summary { display: flex; align-items: center; gap: 6px; margin-block: 8px; }
.actions, .bar { flex-wrap: wrap; }
.bar { position: sticky; top: 0; padding: 8px 0; margin: 0; background: var(--surface); z-index: 1; }
.bar strong { flex: 1; }
.room-panel button { padding: 5px 8px; color: var(--accent); background: var(--tint); border-radius: 5px; white-space: nowrap; }
.room-panel button:disabled { cursor: default; opacity: .48; }
.room-panel button.primary { color: white; background: var(--accent); }
.room-panel button.save { width: 100%; padding: 8px; margin-top: 10px; }
.bar button { background: transparent; }
.summary { justify-content: space-between; color: var(--green); padding: 9px; border-radius: 5px; background: var(--green-tint); }
.summary strong { font-size: 18px; }
p { margin: 6px 0; font-size: 12px; color: var(--muted); }
.warning { color: var(--amber); }
.success { color: var(--green); }
fieldset { border: none; padding: 0; margin: 0; min-width: 0; }
.line input, select { border: 1px solid var(--line); background: var(--surface); border-radius: 4px; padding: 5px; min-width: 0; flex: 1; width: 0; color: inherit; }
details { border-top: 1px solid var(--line); padding-block: 7px; }
summary { font-weight: 600; cursor: pointer; }
.opening { background: var(--wash); padding: 1px 6px; margin-block: 6px; border-radius: 5px; }
</style>
