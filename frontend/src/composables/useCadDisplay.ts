import { computed, ref, shallowRef, watch, type Ref } from 'vue'
import { fontFamilies, isDefinitionPoint, type Drawing, type FontFamily } from '../types/cad'

/** 共享图层状态，确保实际显示、查找结果和框选统计使用同一套可见性规则。 */
export function useCadDisplay(data: Ref<Drawing | undefined>) {
  const original = ref(false)
  const weights = ref(true)
  const linetypes = ref(true)
  const font = ref<FontFamily | ''>('')
  const definitions = ref(false)
  const hidden = shallowRef(new Set<string>())
  const solo = ref('')
  let previousDefinitions = false
  const query = ref('')
  const definitionCount = computed(() => data.value?.entities.filter(isDefinitionPoint).length ?? 0)

  /** 只恢复图层状态，不改单位、标定和图纸原件。 */
  function resetLayers() {
    hidden.value = new Set(data.value?.layers.filter(l => l.off || l.frozen).map(l => l.name))
    solo.value = ''
    definitions.value = false
  }
  watch(data, (next, prior) => {
    // 同一原件后台更新字形时沿用临时显隐和单独查看状态。
    if (!next || !prior || next.report.source_sha256 !== prior.report.source_sha256) resetLayers()
  })

  /** 单独查看以有效图层为准，退出时保留之前的所有勾选。 */
  function isolate(name: string) {
    // 单独查看 Defpoints 时临时打开定义点，切换或退出时恢复之前的偏好。
    if (solo.value.toLowerCase() === 'defpoints') definitions.value = previousDefinitions
    solo.value = solo.value === name ? '' : name
    if (solo.value.toLowerCase() === 'defpoints') {
      previousDefinitions = definitions.value
      definitions.value = true
    }
  }

  /** 用户主动打开子图层时，同步开启承载其图元的上级参照层。 */
  function toggleLayer(name: string) {
    const next = new Set(hidden.value)
    if (next.has(name)) {
      next.delete(name)
      for (const style of data.value?.styles ?? []) {
        if (style.layers[0] === name) style.layers.forEach(layer => next.delete(layer))
      }
    } else next.add(name)
    hidden.value = next
    solo.value = ''
  }

  const rows = computed(() => {
    const count = new Map<string, number>()
    const drawing = data.value
    if (!drawing) return []
    for (const e of drawing.entities) count.set(e.layer, (count.get(e.layer) ?? 0) + 1)
    return drawing.layers.map(l => ({ ...l, count: count.get(l.name) ?? 0 }))
      .sort((a, b) => b.count - a.count || a.name.localeCompare(b.name, 'zh-CN'))
  })
  const filtered = computed(() => rows.value.filter(l => l.name.toLowerCase().includes(query.value.trim().toLowerCase())))
  const active = computed(() => data.value?.styles.map(style =>
    solo.value ? style.layers[0] === solo.value : !style.layers.some(l => hidden.value.has(l))) ?? [])
  const visible = computed(() => {
    const enabled = active.value
    const show = definitions.value
    return data.value?.entities.filter(e => enabled[e.style_id] && (show || !isDefinitionPoint(e))) ?? []
  })

  // 只更新外层继承变量，保持底图原始绘制顺序，避免反复重建数万个 SVG 节点。
  const displayVars = computed(() => {
    const vars: Record<string, string> = {}
    active.value.forEach((on, id) => { if (!on) vars['--show-' + id] = 'none' })
    if (font.value) {
      vars['--font-override'] = fontFamilies[font.value]
      vars['--glyph-display'] = 'none'
      vars['--fallback-display'] = 'inline'
    }
    return vars
  })
  const fonts = computed(() => {
    const unique = new Map<string, { source: string; family: FontFamily; substitute: boolean }>()
    for (const { font, labels } of data.value?.styles ?? []) {
      if (font) unique.set(font.source, font)
      for (const label of labels) unique.set(label.font.source, label.font)
    }
    return [...unique.values()].map(item => ({ ...item, usage: data.value!.font_usage[item.source] }))
  })
  return { original, weights, linetypes, font, fonts, definitions, definitionCount, hidden, solo, query, rows, filtered,
    resetLayers, isolate, toggleLayer, visible, displayVars }
}

/** SVG 使用固定屏幕线宽，虚线需将模型单位投影到当前视口的像素长度。 */
export function useCadDashes(data: Ref<Drawing | undefined>, svg: Ref<SVGSVGElement | undefined>, view: Ref<number[] | undefined>) {
  const size = shallowRef([0, 0])
  watch(svg, (element, _, cleanup) => {
    if (!element) return
    const observer = new ResizeObserver(([entry]) => { size.value = [entry.contentRect.width, entry.contentRect.height] })
    observer.observe(element)
    cleanup(() => observer.disconnect())
  })
  const ratio = computed(() => {
    const box = view.value
    return box ? Math.min(size.value[0] / box[2], size.value[1] / box[3]) : 0
  })
  const dashVars = computed(() => {
    const vars: Record<string, string> = {}
    data.value?.styles.forEach(({ dashes, labels }, id) => {
      if (!dashes.length) return
      // 文字与虚线必须使用相同周期，缩小时合并为连续线以免标记发生漂移。
      if (labels.length) {
        vars['--dash-' + id] = dashes.reduce((a, b) => a + b, 0) * ratio.value < 5
          ? 'none' : dashes.map(n => n * ratio.value).join(' ')
        return
      }
      // 屏幕上不可辨的微小间隔设下限，零长点划段由圆头描边表现。
      vars['--dash-' + id] = dashes.map((n, i) => n === 0 && i % 2 === 0 ? 0 : Math.max(i % 2 ? 2 : 3, n * ratio.value)).join(' ')
    })
    return vars
  })
  const visibleBox = computed(() => {
    const box = view.value
    if (!box || !ratio.value) return
    // SVG 居中等比适配时，视口两侧还会展示 viewBox 之外的模型区域。
    const width = size.value[0] / ratio.value
    const height = size.value[1] / ratio.value
    return [box[0] - (width - box[2]) / 2, box[1] - (height - box[3]) / 2, width, height]
  })
  return { dashVars, ratio, visibleBox }
}
