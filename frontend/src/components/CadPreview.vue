<script lang="ts">
import type { Drawing } from '../types/cad'

// 仅复用同一份经过服务端校验的图纸视图，预览数据被淘汰后不再保留它。
const views = new WeakMap<Drawing, {
  view?: number[]; hidden: Set<string>; solo: string; original: boolean
  weights: boolean; linetypes: boolean; definitions: boolean
}>()
</script>

<script setup lang="ts">
import { computed, defineAsyncComponent, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { ElIcon } from 'element-plus'
import { Aim, Close, Crop, FullScreen, Minus, Plus, RefreshLeft, Search } from '@element-plus/icons-vue'
import { previewDrawing } from '../api/workspace'
import type { Calibration, DrawingGroup, RoomResult } from '../api/room'
import { useQuery } from '../composables/useQuery'
import { useCadViewport } from '../composables/useCadViewport'
import { useCadDisplay, useCadDashes } from '../composables/useCadDisplay'
import { useAuth } from '../stores/auth'
import { fontLabels, type Bounds, type CadEntity, type DiagnosticObject } from '../types/cad'
import CadEntities from './CadEntities.vue'
import CadCanvas from './CadCanvas.vue'
import CadLayerPanel from './CadLayerPanel.vue'
import { useFontRefresh } from '../composables/useFontRefresh'
import ProjectFontButton from './ProjectFontButton.vue'
import CadFontReport from './CadFontReport.vue'

// 仅在查看诊断时加载 Markdown 解析器，避免阻塞底图首次显示。
const CadDiagnosticReport = defineAsyncComponent(() => import('./CadDiagnosticReport.vue'))
const RoomManager = defineAsyncComponent(() => import('./RoomManager.vue'))
const props = defineProps<{ projectId: string; fileId: string; filename: string; main: boolean; writable: boolean }>()
const room = ref<InstanceType<typeof RoomManager>>()
const systemFontsOnly = ref(false)
const uploadResults = ref<string[]>([])
let forceNext = false
const { data, loading, error, reload } = useQuery(signal => {
  const refresh = forceNext
  forceNext = false
  return previewDrawing(props.projectId, props.fileId, signal, systemFontsOnly.value, refresh)
})
const fontStatus = useFontRefresh(props.projectId, props.fileId, systemFontsOnly, data, error)
const display = useCadDisplay(data)

/** 重新检测和工具栏刷新共用一次强制请求，不影响后续正常切换。 */
function refresh() {
  forceNext = true
  reload()
}
defineExpose({ refresh, loading })

/** 切换来源时取消手动替代字体，查询依赖变化会自动触发一次解析。 */
function switchFonts(systemOnly: boolean) {
  display.font.value = ''
  systemFontsOnly.value = systemOnly
}

/** 一批字体全部处理完成后只刷新一次，保留部分失败的文件提示。 */
function applyFonts(messages: string[]) {
  uploadResults.value = messages
  switchFonts(false)
  refresh()
}

const { original, weights, linetypes, definitions: showDefinitions, definitionCount: definitions, visible, displayVars } = display
const pointPicking = ref(false)
const canvas = ref<InstanceType<typeof CadCanvas>>()
const { svg, picking, panning, selected, selection, view, full, area, fit, zoom, begin, move, end } = useCadViewport(
  data, visible, point => canvas.value?.hit(pointPicking.value ? undefined : point),
)
// 按整份快照决定底图类型，避免切换图层时反复创建和销毁数万个节点。
const large = computed(() => (data.value?.entities.length ?? 0) > 10000)
const canvasUnavailable = ref(false)
const useCanvas = computed(() => large.value && !canvasUnavailable.value && typeof Path2D !== 'undefined' && !!Path2D.prototype.addPath)
const dense = computed(() => !!(large.value && full.value && view.value && view.value[2] > (full.value.max[0] - full.value.min[0]) / 3))
const { dashVars, ratio, visibleBox } = useCadDashes(data, svg, view)
const viewport = { view: visibleBox, ratio, linetypes }
const pen = computed(() => selected.value && data.value?.styles[selected.value.style_id])
const unit = ref('')
const calibration = ref<number>()
const reference = ref<Calibration>()
const knownLength = ref<number>()
const calibrating = ref(false)
const panel = ref<'report' | 'find' | 'layers' | 'room'>()
const focus = shallowRef<{ item: DiagnosticObject; view?: number[]; selected?: CadEntity }>()
// 水平或垂直范围的矩形没有面积，改用折线描边，避免凭空扩展世界坐标。
const rangeOutline = computed(() => {
  const bounds = focus.value?.item.bounds
  if (!bounds) return ''
  const [x, y] = bounds.min
  const [u, v] = bounds.max
  return x === u || y === v ? 'M' + x + ',' + y + 'L' + u + ',' + v : 'M' + x + ',' + y + 'H' + u + 'V' + v + 'H' + x + 'Z'
})
const search = ref('')
const expanded = ref(false)
const factors: Record<string, number> = { mm: 1, cm: 10, m: 1000, km: 1000000, in: 25.4, ft: 304.8, yd: 914.4 }
const scale = computed(() => unit.value === 'custom' ? calibration.value : factors[unit.value])
const lineLength = computed(() => {
  const entity = selected.value
  if (entity?.kind !== 'LINE') return 0
  // 只在二维直线上用端点差计算长度，曲线的包围盒不代表弧长。
  return Math.hypot(...entity.bounds.max.map((v, i) => v - entity.bounds.min[i]))
})
watch(selected, () => { calibrating.value = false; knownLength.value = undefined })
const storageKey = ['draw-pivot', 'cad', useAuth().user?.id, props.projectId, props.fileId].join(':')
const report = computed(() => data.value?.report)
const fontWarnings = computed(() => data.value?.font_dependencies.filter(item => item.status !== 'available').length ?? 0)
watch(visible, entities => {
  if (selected.value && !entities.some(e => e.id === selected.value?.id)) selected.value = undefined
})
const issues = computed(() => report.value?.issues.filter(i =>
  i.code !== 'PREVIEW_ONLY' && !(unit.value && i.code === 'UNIT_UNCONFIRMED')) ?? [])
const matches = computed(() => {
  const query = search.value.trim().toUpperCase()
  const result: CadEntity[] = []
  for (const entity of visible.value ?? []) {
    const style = data.value!.styles[entity.style_id]
    if (!query || [entity.id, entity.handle, entity.layer, entity.kind, entity.text, style.linetype].some(v => v?.toUpperCase().includes(query))
      || style.labels.some(label => label.text.toUpperCase().includes(query))) {
      result.push(entity)
      if (result.length === 80) break
    }
  }
  return result
})
const candidates = computed(() => {
  const box = selection.value
  if (!box) return 0
  // 与服务端提取保持相同的包围盒相交规则，不裁剪跨界图元。
  return visible.value?.filter(e => box.min.every((v, i) => v <= e.bounds.max[i] && box.max[i] >= e.bounds.min[i])).length
})

onBeforeUnmount(() => {
  if (data.value) views.set(data.value, {
    view: (focus.value ? focus.value.view : view.value)?.slice(), hidden: new Set(display.hidden.value), solo: display.solo.value,
    original: original.value, weights: weights.value, linetypes: linetypes.value, definitions: showDefinitions.value,
  })
})

// 仅在服务端确认图纸未变时恢复会话内的视图。持久化存储只保留选区及标定。
watch(data, (drawing, prior) => {
  // 后台字体刷新保留视口、选区、标定和房间编辑器，按编号重新关联已选实体。
  if (drawing && prior && drawing.report.source_sha256 === prior.report.source_sha256) {
    if (selected.value) selected.value = drawing.entities.find(entity => entity.id === selected.value?.id)
    return
  }
  // 重新检测或换图后丢弃旧快照的实例路径和高亮，禁止跨版本定位。
  focus.value = undefined
  selected.value = undefined
  if (!drawing) return
  const previous = views.get(drawing)
  if (previous) {
    display.hidden.value = new Set(previous.hidden)
    display.solo.value = previous.solo
    original.value = previous.original
    weights.value = previous.weights
    linetypes.value = previous.linetypes
    showDefinitions.value = previous.definitions
  }
  if (previous?.view) view.value = previous.view.slice()
  else fit()
  unit.value = drawing.report.source_unit ?? ''
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey) || 'null')
    if (Number.isFinite(saved?.calibration) && saved.calibration > 0) calibration.value = saved.calibration
    if (typeof saved?.reference?.entity_id === 'string' && saved.reference.length_mm > 0) reference.value = saved.reference
    if (saved && typeof saved.unit === 'string' && (saved.unit === '' || Object.hasOwn(factors, saved.unit)
      || (saved.unit === 'custom' && calibration.value))) unit.value = saved.unit
    const box = saved?.selection
    if (Array.isArray(box?.min) && Array.isArray(box.max) && box.min.length === 2 && box.max.length === 2
      && [0, 1].every(i => Number.isFinite(box.min[i]) && Number.isFinite(box.max[i]) && box.min[i] < box.max[i])) {
      selection.value = box
    }
  } catch { /* 存储不可用时仍然支持临时查看。 */ }
})
watch([unit, selection, calibration, reference], () => {
  try {
    localStorage.setItem(storageKey, JSON.stringify({
      unit: unit.value, selection: selection.value, calibration: calibration.value, reference: reference.value,
    }))
  } catch { /* 隐私模式下仅保留当前页面的状态。 */ }
})

/** 保留源图方向并抑制浮点噪声，未知单位不推断比例。 */
function number(value: number) {
  return String(Number(value.toFixed(3)))
}

/** 对已确认的单位显示毫米换算值，未知时只显示图形单位。 */
function size(bounds: Bounds) {
  return bounds.max.map((v, i) => number((v - bounds.min[i]) * (scale.value ?? 1))).join(' × ') + (scale.value ? ' mm' : ' 图形单位')
}

/** 采用分组标定时保留当前选区，只替换源图单位与换算依据。 */
function applyBasis(value: NonNullable<DrawingGroup['basis']>) {
  unit.value = value.unit
  if (value.calibration) {
    calibration.value = value.to_mm[0]
    reference.value = value.calibration
  }
}

/** 恢复确认记录时同步选区、单位及标定依据，不采用其他主图的坐标。 */
function restoreRoom(value: RoomResult) {
  if (value.scope.sha256 !== report.value?.source_sha256) return
  selection.value = value.scope.selection
  unit.value = value.scope.unit ?? ''
  if (value.scope.calibration) {
    reference.value = value.scope.calibration
    calibration.value = value.to_mm?.[0]
  }
  fit(value.scope.selection)
}

/** 将已知实际长度除以直线的源图长度，保留可供房间确认时复核的标定依据。 */
function calibrate() {
  const ratio = (knownLength.value ?? 0) / lineLength.value
  if (!(ratio > 0 && Number.isFinite(ratio)) || !selected.value || !knownLength.value) return
  reference.value = { entity_id: selected.value.id, length_mm: knownLength.value }
  calibration.value = ratio
  unit.value = 'custom'
  calibrating.value = false
}

/** 定位块内独立图元，文字使用整图视图避免零面积视口。 */
function locate(entity: CadEntity) {
  panel.value = undefined
  picking.value = false
  selected.value = entity
  fit(entity.text ? full.value : entity.bounds)
}

/** 对准实际标记查看一个局部，避免短周期线型在整图中小于一个像素。 */
function focusLabel() {
  const entity = selected.value
  if (!entity || !pen.value) return
  const marks = data.value?.line_marks[entity.id]
  if (!marks?.length) return
  const [, x, y] = marks.find(mark => mark[3] !== marks[0][3]) ?? marks[Math.floor(marks.length / 2)]
  const radius = pen.value.dashes.reduce((a, b) => a + b, 0) * 2.5
  linetypes.value = true
  panel.value = undefined
  fit({ min: [x - radius, y - radius * 0.45], max: [x + radius, y + radius * 0.45] })
}

/** 隐藏的父块和定义点也会影响定位，不为查看问题修改用户的图层设置。 */
function locationHint(item: DiagnosticObject) {
  if (item.location === 'source') return '仅来源信息，缺少可靠坐标'
  const solo = display.solo.value
  if (solo && item.layers[0] !== solo) return '正在单独查看图层 ' + solo + '，请先退出单独查看'
  const hidden = !solo && item.layers.find(name => display.hidden.value.has(name))
  if (hidden) return '图层 ' + hidden + ' 已隐藏，请在「图层」中开启'
  if (item.kind === 'POINT' && item.layers[0].toLowerCase() === 'defpoints' && !showDefinitions.value) {
    return '请先开启「显示定义点」'
  }
  return ''
}

/** 仅在本次快照中查找完整实例路径。范围没有对应图元时只画虚线框。 */
function locateDiagnostic(item: DiagnosticObject) {
  if (locationHint(item) || !report.value?.objects.includes(item)) return
  const entity = item.location === 'entity' ? visible.value.find(e => e.id === item.path) : undefined
  const bounds = entity?.bounds ?? item.bounds
  if (!bounds) return
  focus.value = { item, view: view.value?.slice(), selected: selected.value }
  picking.value = false
  selected.value = entity
  fit(bounds)
}

/** 退出诊断时还原进入前的视野和选择，保留原来的报告滚动位置。 */
function restoreDiagnostic() {
  if (!focus.value) return
  view.value = focus.value.view
  selected.value = focus.value.selected
  focus.value = undefined
}

/** 优先退出临时定位，避免同时退出大图。 */
function escapePanel() {
  if (panel.value === 'room') {
    if (pointPicking.value) pointPicking.value = false
    else if (picking.value) picking.value = false
    else room.value?.close()
    return
  }
  if (focus.value) return restoreDiagnostic()
  panel.value = undefined
  expanded.value = false
}

/** 切换诊断、图层或查找面板，避免浮层遮住交互选区。 */
function toggle(name: 'report' | 'find' | 'layers' | 'room') {
  if (panel.value === 'room') {
    room.value?.close()
    if (panel.value || name === 'room') return
  }
  if (focus.value) {
    restoreDiagnostic()
    if (name === 'report') return
  }
  panel.value = panel.value === name ? undefined : name
  picking.value = false
}

/** 框选过程中暂时收起房间面板，完成后继续使用同一个草稿。 */
function pickRoom() {
  pointPicking.value = false
  if (panel.value !== 'room') panel.value = undefined
  picking.value = !picking.value
}

/** 点选时保留原选区，允许继续平移和缩放；焦点留在底图以支持 Esc 取消。 */
function startPoint() {
  picking.value = false
  pointPicking.value = true
  svg.value?.focus({ preventScroll: true })
}

/** 只有一次完整单击才切回编辑器，触摸取消和拖动保持待点选状态。 */
function finishGesture(event: PointerEvent) {
  const seed = end(event, pointPicking.value)
  if (!seed) return
  pointPicking.value = false
  room.value?.recognizePoint(seed)
}

// 主动重载或切换面板后不能把上次的点击模式带到新底图。
watch([panel, data], ([name, drawing]) => {
  if (name !== 'room' || !drawing) pointPicking.value = false
})
</script>

<template>
  <div v-if="loading" class="preview-area"><p role="status">正在预检 DWG 并提取图元…</p></div>
  <div v-else-if="error" class="preview-area">
    <div class="board-intro"><p role="alert">{{ error }}</p><button class="text-action" @click="refresh">重试解析</button></div>
  </div>
  <div v-else-if="data && report" class="cad" :class="{ expanded }" @keydown.esc="escapePanel">
    <div class="cad-tools">
      <button title="放大" aria-label="放大" @click="zoom(0.75)"><ElIcon><Plus /></ElIcon></button>
      <button title="缩小" aria-label="缩小" @click="zoom(4 / 3)"><ElIcon><Minus /></ElIcon></button>
      <button title="适应窗口" aria-label="适应窗口" @click="fit()"><ElIcon><Aim /></ElIcon></button>
      <button title="框选范围" :aria-pressed="picking" :disabled="!full || !!focus" @click="pickRoom">
        <ElIcon><Crop /></ElIcon>框选
      </button>
      <button v-if="main" :aria-pressed="panel === 'room'" :disabled="!view || !full" @click="toggle('room')">房间管理</button>
      <button title="查找图元" aria-label="查找图元" :aria-pressed="panel === 'find'" @click="toggle('find')">
        <ElIcon><Search /></ElIcon>
      </button>
      <button title="图层与样式" :aria-pressed="panel === 'layers'" @click="toggle('layers')">图层</button>
      <button title="切换原图配色和统一配色" aria-label="原图配色" :aria-pressed="original" @click="original = !original">原图配色</button>
      <button :class="{ warning: issues.length || fontWarnings }" :aria-pressed="panel === 'report'" @click="toggle('report')">
        诊断{{ issues.length ? ' · ' + issues.length : '' }}{{ fontWarnings ? ' · 字体 ' + fontWarnings : '' }}
      </button>
      <button class="expand" :aria-label="expanded ? '退出大图' : '查看大图'" @click="expanded = !expanded">
        <ElIcon><Close v-if="expanded" /><FullScreen v-else /></ElIcon>
      </button>
    </div>
    <div class="canvas" :class="{ 'cad-original': original, 'cad-weights': weights }">
      <span v-if="fontStatus" class="font-sync" role="status">{{ fontStatus }}</span>
      <CadCanvas v-if="useCanvas && visibleBox && (full || focus)" ref="canvas" :key="data.font_revision" @unavailable="canvasUnavailable = true"
        :drawing="data" :visible="visible" :box="visibleBox" :ratio="ratio" :selected="selected"
        :original="original" :weights="weights" :dense="dense" :linetypes="linetypes" :font="display.font.value" />
      <svg v-if="view && (full || focus)" ref="svg" tabindex="-1" aria-label="模型空间底图" :viewBox="view.join(' ')" :class="{ picking: picking || pointPicking, panning }"
        @wheel.prevent="zoom($event.deltaY < 0 ? 0.84 : 1 / 0.84, $event)"
        @pointerdown="begin" @pointermove="move" @pointerleave="canvas?.hit()" @pointerup="finishGesture" @pointercancel="end" @lostpointercapture="end">
        <!-- 只绑定数值路径和转义后的纯文本。图元沿用源坐标，文字单独恢复朝向。 -->
        <g transform="scale(1 -1)" :class="{ dense }">
          <!-- 大图只保留交互叠层，视口反变换和选区仍共用 SVG 源坐标。 -->
          <g v-if="!useCanvas" :class="{ 'hide-definitions': !showDefinitions }" :style="[displayVars, linetypes ? dashVars : {}]">
            <CadEntities :key="data.font_revision" v-memo="[data]" :drawing="data" :viewport="viewport" />
            <use v-if="selected" :href="'#cad-' + selected.id" class="picked" />
          </g>
          <path v-if="rangeOutline" class="diagnostic-range" vector-effect="non-scaling-stroke" :d="rangeOutline" />
          <rect v-if="area && !pointPicking" class="selection" vector-effect="non-scaling-stroke" :x="area.min[0]" :y="area.min[1]"
            :width="area.max[0] - area.min[0]" :height="area.max[1] - area.min[1]" />
        </g>
      </svg>
      <p v-else>模型空间没有可预览图元，请查看诊断报告。</p>
      <div v-if="!visible.length && full && !panel" class="hint">没有可见图元，请在图层中恢复显示</div>
      <div v-else-if="pointPicking" class="hint point-hint" role="status">
        点击房间内部，避开墙线和门窗
        <button @click="pointPicking = false">取消点选</button>
      </div>
      <div v-else-if="picking" class="hint">拖动框选范围，边界自动吸附</div>
      <div v-else-if="!unit && !panel" class="hint">单位待确认 · 请在下方选择源图单位</div>
      <button v-if="focus" class="restore" @click="restoreDiagnostic">
        {{ focus.item.bounds ? '仅范围' : '图元' }} #{{ focus.item.path }} · 返回原视野
      </button>
      <RoomManager v-if="panel === 'room' && view && report.source_sha256" ref="room"
        :project-id="projectId" :file-id="fileId" :sha256="report.source_sha256" :writable="writable"
        :selection="selection" :unit="unit" :calibration="reference" :view="view" :ratio="ratio" :picking="picking || pointPicking" @point="startPoint"
        @close="panel = undefined; picking = false" @select="pickRoom" @range="selection = $event" @restore="restoreRoom" @basis="applyBasis" @fit="fit" />
      <aside v-else-if="panel && panel !== 'room'" v-show="!focus" :class="{ report: panel === 'report' }">
        <header>{{ panel === 'report' ? '图纸诊断报告' : panel === 'layers' ? '图层与样式' : '定位图元' }}
          <button aria-label="关闭面板" @click="panel = undefined"><ElIcon><Close /></ElIcon></button>
        </header>
        <CadLayerPanel v-if="panel === 'layers'" :display="display" @fit="fit()" />
        <CadDiagnosticReport v-else-if="panel === 'report'" :drawing="data" :filename="filename" :unit="unit"
          :scale="scale" :system-only="systemFontsOnly" :location-hint="locationHint" @locate="locateDiagnostic">
          <template #fonts>
            <ProjectFontButton :project-id="projectId" :writable="writable" />
            <CadFontReport :fonts="data.font_dependencies" :count="fontWarnings" :system-only="systemFontsOnly"
              @reload="refresh" @system="switchFonts" @uploaded="applyFonts" />
            <div v-if="uploadResults.length" role="status" class="upload-results">
              <div v-for="(message, index) in uploadResults" :key="index">{{ message }}</div>
              <button class="text-action" @click="uploadResults = []">收起上传结果</button>
            </div>
          </template>
          <template #definitions>
            <label v-if="definitions"><input v-model="showDefinitions" type="checkbox" /> 显示定义点（{{ definitions }}）</label>
          </template>
        </CadDiagnosticReport>
        <template v-else>
          <input v-model="search" class="field-control" aria-label="搜索图元" placeholder="句柄、图层、类型、线型或文字" />
          <button v-for="entity in matches" :key="entity.id" class="match" @click="locate(entity)">
            #{{ entity.id }} · {{ entity.layer }} · {{ entity.kind }}
          </button>
          <p v-if="!matches?.length">未找到匹配图元</p>
          <p v-if="matches?.length === 80">仅显示前 80 条，请缩小搜索范围。</p>
        </template>
      </aside>
    </div>
    <div class="cad-info">
      <div v-if="selected || calibrating || area" class="cad-details">
        <div v-if="selected" class="readout">
          <span>#{{ selected.id }} · {{ selected.layer }} · {{ selected.kind }}
            <template v-if="lineLength"> · 长 {{ number(lineLength * (scale ?? 1)) }} {{ scale ? 'mm' : '图形单位' }}</template>
            <template v-else-if="!selected.text"> · {{ size(selected.bounds) }}</template>
            <small v-if="pen" class="pen">{{ pen.color }} · {{ pen.linetype }} · {{ pen.weight_mm }} mm
              <template v-if="pen.font"> · {{ pen.font.source }} →
                {{ data.runs[selected.id] && !display.font.value ? (data.substitutions[selected.id] ?? '矢量字形') : fontLabels[display.font.value || pen.font.family] }}
              </template>
              <template v-if="pen.labels.length"> · {{ pen.labels.map(label => label.text).join(' / ') }}（放大可见）</template>
            </small>
          </span>
          <button v-if="data.line_marks[selected.id]" class="adjust" @click="focusLabel">查看线型</button>
          <button v-if="lineLength" class="adjust" :aria-pressed="calibrating" @click="calibrating = !calibrating">标定</button>
          <button aria-label="取消定位" @click="selected = undefined"><ElIcon><Close /></ElIcon></button>
        </div>
        <form v-if="calibrating" class="readout" @submit.prevent="calibrate">
          <label>实际长度 <input v-model.number="knownLength" class="field-control" type="number" required min="0" step="any" /> mm</label>
          <button type="submit" :disabled="!knownLength || knownLength <= 0">应用比例</button>
        </form>
        <div v-if="area" class="readout">
          <span>选区 {{ size(area) }} · 源坐标 X {{ number(area.min[0]) }} Y {{ number(area.min[1]) }}
            <template v-if="area === selection"> · {{ candidates }} 个候选</template>
          </span>
          <button aria-label="清除选区" @click="selection = undefined"><ElIcon><RefreshLeft /></ElIcon></button>
        </div>
      </div>
      <div class="readout">
        <span>{{ visible?.length }} 个图元<template v-if="full"> · {{ size(full) }}</template></span>
        <select v-model="unit" class="field-control" aria-label="源图单位">
          <option value="">单位待确认</option>
          <option v-if="calibration" value="custom">已标定</option>
          <option v-for="key in Object.keys(factors)" :key="key" :value="key">单位 {{ key }}</option>
        </select>
      </div>
    </div>
  </div>
</template>

<style scoped>
.upload-results { overflow-wrap: anywhere; margin-block: 8px; }
.cad { flex: 1; min-height: 0; display: flex; flex-direction: column; font-size: 13px; background: var(--surface); }
.cad.expanded { position: fixed; inset: 0; z-index: 2000; }
.cad-tools, .readout, aside header { display: flex; align-items: center; gap: 4px; }
.cad-tools { padding: 7px 10px; flex-wrap: wrap; }
.cad .cad-tools button, .cad .readout button, .cad aside button {
  display: inline-flex; gap: 5px; align-items: center; justify-content: center; color: var(--ink);
  padding: 0 7px; min-height: 29px; border-radius: 6px; font-size: 13px;
}
.cad .el-icon { font-size: 17px; }
.cad .cad-tools .expand { margin-left: auto; }
.cad .cad-tools button[aria-pressed=true], .cad .cad-tools button:hover, .cad aside button:hover {
  background: var(--tint); color: var(--accent);
}
.cad .cad-tools .warning, aside .warning { color: #a35607; }
.canvas {
  --cad-paper: #f2f0e8;
  /* 使用高对比度 SVG 手形光标，避免 Windows Chromium 硬件加速下原生 grab/grabbing 透明不可见。 */
  --cad-cursor-grab: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='24' height='24' viewBox='0 0 24 24'%3E%3Cpath fill='%23ffffff' stroke='%231f2328' stroke-width='1.5' stroke-linecap='round' stroke-linejoin='round' d='M8.5 20.5c-.6-1.4-1.3-2.5-2.6-4.1l-1.9-2.4a1.3 1.3 0 0 1 2-1.7l1.5 1.5V6.3a1.25 1.25 0 0 1 2.5 0v4.2V4.7a1.25 1.25 0 0 1 2.5 0v5.6V5.7a1.25 1.25 0 0 1 2.5 0v5.1V8.1a1.25 1.25 0 0 1 2.5 0v6.2c0 2.5-.9 4.5-2 6.2z'/%3E%3C/svg%3E") 12 12, grab;
  --cad-cursor-grabbing: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='24' height='24' viewBox='0 0 24 24'%3E%3Cpath fill='%23ffffff' stroke='%231f2328' stroke-width='1.5' stroke-linecap='round' stroke-linejoin='round' d='M8.5 20.2c-.8-1.4-1.7-2.6-2.8-4.1l-1.1-1.6a1.3 1.3 0 0 1 2.1-1.5l.8.9v-3.7a1.3 1.3 0 0 1 2.6 0v1.4v-2.1a1.3 1.3 0 0 1 2.6 0v2.1v-1.7a1.3 1.3 0 0 1 2.6 0v1.9v-1a1.25 1.25 0 0 1 2.5 0v4c0 2.3-.9 4-2 5.4z'/%3E%3C/svg%3E") 12 12, grabbing;
  flex: 1; min-height: 0; position: relative; display: grid; place-items: center; color: var(--ink);
  background: radial-gradient(#d6d1c6 0.8px, transparent 1px) 0 0 / 19px 19px, var(--cad-paper);
}
.font-sync { position: absolute; left: 8px; bottom: 8px; z-index: 1; background: var(--surface); padding: 6px 10px; font-size: 12px; pointer-events: none; }
.canvas > svg { position: absolute; width: 100%; height: 100%; inset: 0; cursor: var(--cad-cursor-grab); touch-action: none; user-select: none; }
.canvas > svg:active:not(.picking) { cursor: var(--cad-cursor-grabbing); }
.canvas > svg.picking { cursor: crosshair; }
.canvas > svg.panning { cursor: var(--cad-cursor-grabbing); }
.dense { --weight: 0.8; }
.hide-definitions :deep(.definition-point) { display: none !important; }
.canvas.cad-original { --cad-paper: #172333; background: var(--cad-paper); color: #ebf1fb; }
.cad-original :deep([data-entity]), .cad-original :deep(.line-marks) { color: var(--highlight, var(--ink-native)); }
.cad-weights :deep(path[data-entity]:not(.point, .solid, .wipeout)) { stroke-width: var(--focus-weight, var(--mm)); }
.cad-original .selection { stroke: #61decf; fill: #61decf24; }
.cad-original .picked { --highlight: #ffc45c; }
.diagnostic-range { pointer-events: none; stroke: #db601b; stroke-width: 3; stroke-dasharray: 7 4; fill: #ef802526; }
.restore {
  position: absolute; top: 8px; right: 8px; max-width: 94%; overflow-wrap: anywhere; background: var(--ink);
  color: var(--surface); border-radius: 5px; padding: 7px 10px;
}
.pen { display: block; font-size: 11px; color: var(--muted); }
svg:not(.picking, .panning) :deep([data-entity]:hover) { color: #bb4216; cursor: pointer; }
.picked { pointer-events: none; --highlight: #bb4216; --weight: 3.5; --focus-weight: 3.5; }
.selection { pointer-events: none; stroke: #126d5b; fill: #227e6524; stroke-dasharray: 6 3; stroke-width: 1.6; }
.cad-info {
  display: flex; flex-direction: column; flex: none; max-height: max(116px, 46%);
  padding: 8px 12px max(12px, env(safe-area-inset-bottom)); border-top: 1px solid var(--line);
  color: var(--ink); font-variant-numeric: tabular-nums; font-size: 12px; line-height: 1.5;
}
/* 多行图元、标定和选区信息单独滚动，始终为画布与单位选择保留空间。 */
.cad-details { overflow-y: auto; border-bottom: 1px solid var(--line); }
.cad-info > .readout { flex: none; }
.readout { justify-content: space-between; min-height: 28px; overflow-wrap: anywhere; }
.readout + .readout { border-top: 1px solid var(--line); }
.cad .readout .adjust, .cad form button { color: var(--accent); margin-left: auto; flex-shrink: 0; }
.cad form input { width: 85px; }
.readout .field-control { --field-inset: 8px; height: 28px; flex-shrink: 0; }
.hint { position: absolute; top: 10px; padding: 5px 10px; background: #2b2926f2; border-radius: 5px; color: #ffead1; pointer-events: none; }
.point-hint { display: flex; align-items: center; gap: 12px; max-width: calc(100% - 20px); }
.point-hint button { color: white; text-decoration: underline; white-space: nowrap; pointer-events: auto; padding: 5px; }
aside {
  position: absolute; top: 8px; right: 8px; max-height: calc(100% - 16px); width: min(320px, 96%); box-sizing: border-box;
  background: var(--surface); color: var(--ink); border-radius: 5px; overflow: auto; padding: 10px 14px; overflow-wrap: anywhere;
}
aside header { font-weight: 600; justify-content: space-between; }
aside.report { width: min(364px, calc(100% - 16px)); padding-top: 0; box-shadow: 0 2px 12px #29292318; }
aside.report header {
  position: sticky; top: 0; z-index: 1; padding-block: 6px; background: var(--surface);
  border-bottom: 1px solid var(--line); font-size: 14px;
}
aside p { line-height: 1.65; margin: 7px 0; }
.cad aside .match { width: 100%; justify-content: flex-start; text-align: left; }
.cad aside input.field-control { width: 100%; margin: 6px 0; --field-inset: 10px; height: 32px; }
@media (max-width: 450px), (min-width: 901px) and (max-width: 990px) {
  .cad .cad-tools button { padding-inline: 4px; min-height: 34px; }
  .cad-tools { gap: 2px; padding: 4px 5px; }
}
</style>
