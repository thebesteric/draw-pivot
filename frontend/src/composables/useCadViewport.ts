import { computed, ref, shallowRef, type Ref } from 'vue'
import type { Bounds, CadEntity, Drawing, Point } from '../types/cad'

/** 规范反向拖动产生的矩形，保证最小点位于源图左下角。 */
function rectangle(a: Point, b: Point): Bounds {
  return { min: [Math.min(a[0], b[0]), Math.min(a[1], b[1])], max: [Math.max(a[0], b[0]), Math.max(a[1], b[1])] }
}

/** 统一管理视口变换和拖动，大图用原图坐标拾取，小图沿用 SVG 元素命中。 */
export function useCadViewport(data: Ref<Drawing | undefined>, visible: Ref<CadEntity[]>, hit?: (point?: Point) => CadEntity | undefined) {
  const svg = ref<SVGSVGElement>()
  const picking = ref(false)
  const panning = ref(false)
  const selected = shallowRef<CadEntity>()
  const selection = ref<Bounds>()
  const draft = ref<Bounds>()
  const view = ref<number[]>()
  const full = computed(() => {
    // 源图中已隐藏的远端对象不能缩小当前可见范围，全部隐藏时保留视口以便恢复。
    if (!visible.value.length) return data.value?.report.bounds_source
    const box: Bounds = { min: [Infinity, Infinity], max: [-Infinity, -Infinity] }
    for (const { bounds } of visible.value) {
      for (let i = 0; i < 2; i++) {
        box.min[i] = Math.min(box.min[i], bounds.min[i])
        box.max[i] = Math.max(box.max[i], bounds.max[i])
      }
    }
    return box
  })
  const area = computed(() => draft.value ?? selection.value)
  let drag: { pointer: number; start: Point; inverse: DOMMatrix; view: number[]; target?: string; moved: boolean } | undefined

  /** 给水平线、竖线及仅含文字的图纸留出非零显示范围。 */
  function fit(bounds = full.value) {
    if (!bounds) return
    const [x, y] = bounds.min
    const width = bounds.max[0] - x
    const height = bounds.max[1] - y
    const margin = (Math.max(width, height) || 1) * 0.09
    view.value = [x - margin, -bounds.max[1] - margin, width + margin * 2, height + margin * 2]
  }

  /** 在 SVG 反变换后恢复源图向上的 Y 轴，留白、滚动和缩放均由矩阵处理。 */
  function point(event: MouseEvent, inverse: DOMMatrix): Point {
    const p = new DOMPoint(event.clientX, event.clientY).matrixTransform(inverse)
    return [p.x, -p.y]
  }

  /** 以光标或视口中心为基点缩放，防止缩放到无意义的尺度。 */
  function zoom(factor: number, event?: WheelEvent) {
    if (!view.value || drag || !full.value) return
    const [x, y, w, h] = view.value
    const span = Math.max(...full.value.max.map((v, i) => v - full.value!.min[i])) || 1
    // 查看短周期线型时视口可能已小于常规下限，仍需允许向外缩放。
    if ((factor > 1 && Math.max(w, h) * factor > span * 16) || (factor < 1 && Math.max(w, h) * factor < span / 10000)) return
    const inverse = svg.value?.getScreenCTM()?.inverse()
    const [cx, cy] = event && inverse ? point(event, inverse) : [x + w / 2, -y - h / 2]
    view.value = [cx + (x - cx) * factor, -cy + (y + cy) * factor, w * factor, h * factor]
  }

  /** 记录起始变换，平移中始终使用同一坐标系计算差值。 */
  function begin(event: PointerEvent) {
    const inverse = svg.value?.getScreenCTM()?.inverse()
    if (!inverse || !view.value || event.button !== 0 || drag) return
    svg.value!.setPointerCapture(event.pointerId)
    const start = point(event, inverse)
    const target = (event.target as Element).closest('[data-entity]')?.getAttribute('data-entity') ?? hit?.(start)?.id
    drag = { pointer: event.pointerId, start, inverse, view: view.value, target, moved: false }
  }

  /** 将距外边界六个屏幕像素内的框选端点吸附到图纸边界。 */
  function snap(p: Point, tolerance: number): Point {
    const bounds = full.value!
    return p.map((value, i) => {
      const edge = Math.abs(value - bounds.min[i]) < Math.abs(value - bounds.max[i]) ? bounds.min[i] : bounds.max[i]
      return Math.abs(value - edge) < tolerance ? edge : value
    }) as Point
  }

  /** 空闲时检测大图悬停，拖动超过三个屏幕像素后才执行平移或绘制选区。 */
  function move(event: PointerEvent) {
    if (!drag && hit && !picking.value && event.pointerType === 'mouse') {
      const inverse = svg.value?.getScreenCTM()?.inverse()
      if (inverse) hit(point(event, inverse))
    }
    if (!drag || event.pointerId !== drag.pointer) return
    const end = point(event, drag.inverse)
    const dx = end[0] - drag.start[0]
    const dy = end[1] - drag.start[1]
    const pixel = drag.inverse.a
    if (!drag.moved && Math.hypot(dx, dy) < pixel * 3) return
    if (!drag.moved) hit?.()
    drag.moved = true
    if (picking.value) {
      draft.value = rectangle(snap(drag.start, pixel * 6), snap(end, pixel * 6))
    } else {
      panning.value = true
      const [x, y, w, h] = drag.view
      view.value = [x - dx, y + dy, w, h]
    }
  }

  /** 仅在未拖动且正常抬起时返回室内点，取消捕获或平移不能触发房间搜索。 */
  function end(event: PointerEvent, capturePoint = false) {
    if (!drag || event.pointerId !== drag.pointer) return
    let seed: Point | undefined
    if (event.type === 'pointerup') {
      move(event)
      const box = draft.value
      if (box && box.min[0] < box.max[0] && box.min[1] < box.max[1]) {
        selection.value = box
        selected.value = undefined
        picking.value = false
      } else if (!drag.moved && !picking.value) {
        if (capturePoint) seed = point(event, drag.inverse)
        else selected.value = visible.value.find(e => e.id === drag?.target)
      }
    }
    drag = undefined
    draft.value = undefined
    panning.value = false
    return seed
  }

  return { svg, picking, panning, selected, selection, view, full, area, fit, zoom, begin, move, end }
}
