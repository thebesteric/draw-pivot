<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ElIcon } from 'element-plus'
import { Aim, Close, Crop, FullScreen, Minus, Plus, RefreshLeft, Search } from '@element-plus/icons-vue'
import { previewDrawing } from '../api/workspace'
import { useQuery } from '../composables/useQuery'
import { useCadViewport } from '../composables/useCadViewport'
import { useCadDisplay, useCadDashes } from '../composables/useCadDisplay'
import { useAuth } from '../stores/auth'
import { fontLabels, type Bounds, type CadEntity } from '../types/cad'
import CadEntities from './CadEntities.vue'
import CadLayerPanel from './CadLayerPanel.vue'
import CadFontReport from './CadFontReport.vue'

const props = defineProps<{ projectId: string; fileId: string }>()
const systemFontsOnly = ref(false)
const uploadResults = ref<string[]>([])
const { data, loading, error, reload } = useQuery(signal =>
  previewDrawing(props.projectId, props.fileId, signal, systemFontsOnly.value))
const display = useCadDisplay(data)

/** 切换来源时取消手动替代字体，查询依赖变化会自动触发一次解析。 */
function switchFonts(systemOnly: boolean) {
  display.font.value = ''
  systemFontsOnly.value = systemOnly
}

/** 一批字体全部处理完成后只刷新一次，保留部分失败的文件提示。 */
function applyFonts(messages: string[]) {
  uploadResults.value = messages
  if (!systemFontsOnly.value) reload()
  switchFonts(false)
}

const { original, weights, linetypes, definitions: showDefinitions, definitionCount: definitions, visible, displayVars } = display
const { svg, picking, selected, selection, view, full, area, fit, zoom, begin, move, end } = useCadViewport(data, visible)
const { dashVars, ratio, visibleBox } = useCadDashes(data, svg, view)
const viewport = { view: visibleBox, ratio, linetypes }
const pen = computed(() => selected.value && data.value?.styles[selected.value.style_id])
const unit = ref('')
const calibration = ref<number>()
const knownLength = ref<number>()
const calibrating = ref(false)
const panel = ref<'report' | 'find' | 'layers'>()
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
const reasons: Record<string, string> = {
  EMPTY_ATTRIBUTE: '空属性', INVISIBLE_ATTRIBUTE: '不可见属性', EMPTY_TEXT: '空文字', HIDDEN_POINT: '隐藏点',
  GRADIENT_AS_SOLID: '渐变以实色显示', PATTERN_OUTLINE: '图案仅显示轮廓', RELATIVE_POINT_SIZE: '相对点大小估算',
  LINETYPE_AS_SOLID: '未识别的线型按实线显示', COMPLEX_LINETYPE: '复杂线型省略内嵌文字或形状',
  LINE_LABEL_LIMIT: '线型过密，仅显示线段和间隔',
}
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

// 只恢复本账号在同一原件上的查看偏好，不在浏览器保存图纸或令牌。
watch(data, drawing => {
  if (!drawing) return
  fit()
  unit.value = drawing.report.source_unit ?? ''
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey) || 'null')
    if (Number.isFinite(saved?.calibration) && saved.calibration > 0) calibration.value = saved.calibration
    if (saved && typeof saved.unit === 'string' && (saved.unit === '' || Object.hasOwn(factors, saved.unit)
      || (saved.unit === 'custom' && calibration.value))) unit.value = saved.unit
    const box = saved?.selection
    if (Array.isArray(box?.min) && Array.isArray(box.max) && box.min.length === 2 && box.max.length === 2
      && [0, 1].every(i => Number.isFinite(box.min[i]) && Number.isFinite(box.max[i]) && box.min[i] < box.max[i])) {
      selection.value = box
    }
  } catch { /* 存储不可用时仍然支持临时查看。 */ }
})
watch([unit, selection, calibration], () => {
  try {
    localStorage.setItem(storageKey, JSON.stringify({ unit: unit.value, selection: selection.value, calibration: calibration.value }))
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

/** 将已知实际长度除以直线的源图长度，比例只影响此文件的预览读数。 */
function calibrate() {
  const ratio = (knownLength.value ?? 0) / lineLength.value
  if (!(ratio > 0 && Number.isFinite(ratio))) return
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

/** 切换预检或查找面板，避免浮层遮住交互选区。 */
function toggle(name: 'report' | 'find' | 'layers') {
  panel.value = panel.value === name ? undefined : name
  picking.value = false
}
</script>

<template>
  <div v-if="loading" class="preview-area"><p role="status">正在预检 DWG 并提取图元…</p></div>
  <div v-else-if="error" class="preview-area">
    <div class="board-intro"><p role="alert">{{ error }}</p><button class="text-action" @click="reload">重试解析</button></div>
  </div>
  <div v-else-if="data && report" class="cad" :class="{ expanded }" @keydown.esc="panel = undefined; expanded = false">
    <div class="cad-tools">
      <button title="放大" aria-label="放大" @click="zoom(0.75)"><ElIcon><Plus /></ElIcon></button>
      <button title="缩小" aria-label="缩小" @click="zoom(4 / 3)"><ElIcon><Minus /></ElIcon></button>
      <button title="适应窗口" aria-label="适应窗口" @click="fit()"><ElIcon><Aim /></ElIcon></button>
      <button title="框选范围" :aria-pressed="picking" :disabled="!full" @click="panel = undefined; picking = !picking">
        <ElIcon><Crop /></ElIcon>框选
      </button>
      <button title="查找图元" aria-label="查找图元" :aria-pressed="panel === 'find'" @click="toggle('find')">
        <ElIcon><Search /></ElIcon>
      </button>
      <button title="图层与样式" :aria-pressed="panel === 'layers'" @click="toggle('layers')">图层</button>
      <button title="切换原图配色和统一配色" aria-label="原图配色" :aria-pressed="original" @click="original = !original">原图配色</button>
      <button :class="{ warning: issues.length || fontWarnings }" :aria-pressed="panel === 'report'" @click="toggle('report')">
        预检{{ issues.length ? ' · ' + issues.length : '' }}{{ fontWarnings ? ' · 字体 ' + fontWarnings : '' }}
      </button>
      <button class="expand" :aria-label="expanded ? '退出大图' : '查看大图'" @click="expanded = !expanded">
        <ElIcon><Close v-if="expanded" /><FullScreen v-else /></ElIcon>
      </button>
    </div>
    <div class="canvas" :class="{ 'cad-original': original, 'cad-weights': weights }">
      <svg v-if="full && view" ref="svg" aria-label="模型空间底图" :viewBox="view.join(' ')" :class="{ picking }"
        @wheel.prevent="zoom($event.deltaY < 0 ? 0.84 : 1 / 0.84, $event)"
        @pointerdown="begin" @pointermove="move" @pointerup="end" @pointercancel="end" @lostpointercapture="end">
        <!-- 只绑定数值路径和转义后的纯文本。图元沿用源坐标，文字单独恢复朝向。 -->
        <g transform="scale(1 -1)" :class="{ dense: data.entities.length > 10000 && view[2] > (full.max[0] - full.min[0]) / 3 }">
          <!-- 切换原件会重建组件，单份底图只挂载一次，平移与框选无需比对数万个节点。 -->
          <g :class="{ 'hide-definitions': !showDefinitions }" :style="[displayVars, linetypes ? dashVars : {}]">
            <CadEntities v-memo="[data]" :drawing="data" :viewport="viewport" />
            <use v-if="selected" :href="'#cad-' + selected.id" class="picked" />
          </g>
          <rect v-if="area" class="selection" vector-effect="non-scaling-stroke" :x="area.min[0]" :y="area.min[1]"
            :width="area.max[0] - area.min[0]" :height="area.max[1] - area.min[1]" />
        </g>
      </svg>
      <p v-else>模型空间没有可预览图元，请查看预检报告。</p>
      <div v-if="!visible.length && full && !panel" class="hint">没有可见图元，请在图层中恢复显示</div>
      <div v-else-if="picking" class="hint">拖动框选范围，边界自动吸附</div>
      <div v-else-if="!unit && !panel" class="hint">单位待确认 · 请在下方选择源图单位</div>
      <aside v-if="panel">
        <header>{{ panel === 'report' ? '图纸预检' : panel === 'layers' ? '图层与样式' : '定位图元' }}
          <button aria-label="关闭面板" @click="panel = undefined"><ElIcon><Close /></ElIcon></button>
        </header>
        <CadLayerPanel v-if="panel === 'layers'" :display="display" @fit="fit()" />
        <template v-else-if="panel === 'report'">
          <p>版本 {{ report.dwg_version }} · 原始单位 {{ report.source_unit ?? '未知' }}</p>
          <label v-if="definitions"><input v-model="showDefinitions" type="checkbox" /> 显示定义点（{{ definitions }}）</label>
          <CadFontReport :fonts="data.font_dependencies" :count="fontWarnings" :system-only="systemFontsOnly"
            @reload="reload" @system="switchFonts" @uploaded="applyFonts" />
          <div v-if="uploadResults.length" role="status" class="upload-results">
            <div v-for="(message, index) in uploadResults" :key="index">{{ message }}</div>
            <button class="text-action" @click="uploadResults = []">收起上传结果</button>
          </div>
          <p>布局 {{ report.layouts.join('、') }}</p>
          <p>共 {{ data.layers.length }} 个图层，可在「图层」中查看及切换。</p>
          <p>模型空间 <span v-for="(count, kind) in report.entity_counts" :key="kind">{{ kind }} × {{ count }}　</span></p>
          <p>外部参照 {{ report.dependencies.join('、') || '未发现' }}</p>
          <p>展开后 <span v-for="(count, kind) in report.rendered_counts" :key="kind">{{ kind }} × {{ count }}　</span></p>
          <p v-if="report.rendered_counts.HATCH">含 {{ Object.keys(data.patterns).length }} 个图案、{{ Object.keys(data.gradients).length }} 个线性渐变</p>
          <p v-for="(count, kind) in report.ignored_counts" :key="kind">正常省略 · {{ reasons[kind] ?? kind }} × {{ count }}</p>
          <p v-for="(count, kind) in report.approximate_counts" :key="kind" class="warning">近似显示 · {{ reasons[kind] ?? kind }} × {{ count }}</p>
          <p v-for="(count, kind) in report.failed_counts" :key="kind" class="warning">未显示 · {{ kind }} × {{ count }}</p>
          <p v-for="issue in report.issues" :key="issue.code" :class="{ warning: issues.includes(issue) }">{{ issue.message }}</p>
          <p>点选直线可按已知长度标定。选区与单位仅保存在当前浏览器，图元按包围盒相交筛选。</p>
          <p v-if="unit === 'custom'">1 图形单位 = {{ scale }} mm</p>
        </template>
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
  flex: 1; min-height: 0; position: relative; display: grid; place-items: center; color: var(--ink);
  background: radial-gradient(#d6d1c6 0.8px, transparent 1px) 0 0 / 19px 19px, var(--cad-paper);
}
.canvas > svg { position: absolute; width: 100%; height: 100%; inset: 0; cursor: grab; touch-action: none; user-select: none; }
.canvas > svg:active { cursor: grabbing; }
.canvas > svg.picking { cursor: crosshair; }
.dense { --weight: 0.8; }
.hide-definitions :deep(.definition-point) { display: none !important; }
.canvas.cad-original { --cad-paper: #172333; background: var(--cad-paper); color: #ebf1fb; }
.cad-original :deep([data-entity]), .cad-original :deep(.line-marks) { color: var(--highlight, var(--ink-native)); }
.cad-weights :deep(path[data-entity]:not(.point, .solid, .wipeout)) { stroke-width: var(--focus-weight, var(--mm)); }
.cad-original .selection { stroke: #61decf; fill: #61decf24; }
.cad-original .picked { --highlight: #ffc45c; }
.pen { display: block; font-size: 11px; color: var(--muted); }
svg:not(.picking) :deep([data-entity]:hover) { color: #bb4216; cursor: pointer; }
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
aside {
  position: absolute; top: 8px; right: 8px; max-height: calc(100% - 16px); width: min(320px, 96%); box-sizing: border-box;
  background: var(--surface); color: var(--ink); border-radius: 5px; overflow: auto; padding: 10px 14px; overflow-wrap: anywhere;
}
aside header { font-weight: 600; justify-content: space-between; }
aside p { line-height: 1.65; margin: 7px 0; }
.cad aside .match { width: 100%; justify-content: flex-start; text-align: left; }
.cad aside input.field-control { width: 100%; margin: 6px 0; --field-inset: 10px; height: 32px; }
@media (max-width: 450px), (min-width: 901px) and (max-width: 990px) {
  .cad .cad-tools button { padding-inline: 4px; min-height: 34px; }
  .cad-tools { gap: 2px; padding: 4px 5px; }
}
</style>
