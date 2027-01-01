<script setup lang="ts">
import { computed, onBeforeUnmount, ref, shallowRef, watchEffect } from 'vue'
import type { CadEntity, Drawing, FontFamily, Point } from '../types/cad'
import { CadPainter, type CadFrame } from '../utils/cadPainter'

const props = defineProps<{
  drawing: Drawing; visible: CadEntity[]; box: number[]; ratio: number
  original: boolean; dense: boolean; weights: boolean; linetypes: boolean; font: FontFamily | ''
  selected?: CadEntity
}>()
const base = ref<HTMLCanvasElement>()
const overlay = ref<HTMLCanvasElement>()
const painter = computed(() => new CadPainter(props.drawing))
const hover = shallowRef<CadEntity>()
const emit = defineEmits<{ unavailable: [] }>()
const context = document.createElement('canvas').getContext('2d')
// Safari 对并存的画布有内存限制，快速操作也只复用一张离屏画布。
const buffer = document.createElement('canvas')
onBeforeUnmount(() => {
  buffer.width = 0
  if (base.value) base.value.width = 0
  if (overlay.value) overlay.value.width = 0
})
const frame = computed<CadFrame>(() => ({
  box: props.box, ratio: props.ratio, original: props.original, dense: props.dense,
  weights: props.weights, linetypes: props.linetypes, font: props.font,
  paper: base.value ? getComputedStyle(base.value).getPropertyValue('--cad-paper').trim() : '',
}))
let previous: CadFrame | undefined

/** 在原图坐标下拾取，指针离开或开始拖动后清空悬停高亮。 */
function hit(point?: Point) {
  hover.value = point && context ? painter.value.hit(context, props.visible, point, props.ratio) : undefined
  return hover.value
}
defineExpose({ hit })

/** 将当前等比视口转换成设备像素，避免超大显示器分配过大的绘图缓存。 */
function prepare(canvas: HTMLCanvasElement, current: CadFrame) {
  const [left, top, w, h] = current.box
  const scale = Math.min(current.ratio * window.devicePixelRatio, 8192 / Math.max(w, h), Math.sqrt(12_000_000 / (w * h)))
  const width = Math.max(1, Math.round(w * scale))
  const height = Math.max(1, Math.round(h * scale))
  if (canvas.width !== width) canvas.width = width
  if (canvas.height !== height) canvas.height = height
  const ctx = canvas.getContext('2d')
  if (!ctx) return
  ctx.resetTransform()
  ctx.clearRect(0, 0, width, height)
  ctx.setTransform(width / w, 0, 0, -height / h, -left * width / w, -top * height / h)
  ctx.lineJoin = 'round'
  return ctx
}

// 手势期间先平移、缩放上一帧。新视口稳定后分批绘制，全部完成才替换，避免闪烁和旧任务覆盖新视图。
watchEffect(cleanup => {
  const canvas = base.value
  if (!canvas) return
  const current = frame.value
  const entities = props.visible
  const engine = painter.value
  const [left, top, w, h] = current.box
  hover.value = undefined
  let delay = 0
  if (previous) {
    const [x, y, width, height] = previous.box
    const dx = (x - left) * current.ratio
    const dy = (y - top) * current.ratio
    canvas.style.transform = `translate(${dx}px,${dy}px) scale(${width / w},${height / h})`
    if (previous.box !== current.box) delay = 70
  }
  let task = window.setTimeout(() => {
    const ctx = prepare(buffer, current)
    // 内存紧张时 Safari 可能拒绝分配画布，回退到逐图元 SVG，避免预览空白。
    if (!ctx || !context) return emit('unavailable')
    const draw = engine.renderer(ctx, current)
    let index = 0
    /** 时间片内保持重绘顺序，定期让出主线程以响应关闭、缩放和其他工作台操作。 */
    function paint() {
      const deadline = performance.now() + 8
      while (index < entities.length) {
        draw(entities[index++])
        if (index % 128 === 0 && performance.now() >= deadline) {
          task = window.setTimeout(paint, 0)
          return
        }
      }
      if (!canvas) return
      if (canvas.width !== buffer.width) canvas.width = buffer.width
      if (canvas.height !== buffer.height) canvas.height = buffer.height
      const target = canvas.getContext('2d')
      if (!target) return emit('unavailable')
      target.clearRect(0, 0, canvas.width, canvas.height)
      target.drawImage(buffer, 0, 0)
      canvas.style.transform = ''
      previous = current
      canvas.dataset.rendered = String(entities.length)
    }
    paint()
  }, delay)
  cleanup(() => window.clearTimeout(task))
}, { flush: 'post' })

// 高亮独立于底图，仅重绘当前选中或悬停的图元。
watchEffect(() => {
  if (!overlay.value) return
  const current = frame.value
  const ctx = prepare(overlay.value, current)
  if (!ctx) return emit('unavailable')
  if (props.selected) painter.value.renderer(ctx, current, current.original ? '#ffc45c' : '#bb4216')(props.selected)
  if (hover.value && hover.value !== props.selected) painter.value.renderer(ctx, current, '#bb4216')(hover.value)
}, { flush: 'post' })
</script>

<template>
  <div class="cad-raster" aria-hidden="true">
    <canvas ref="base" />
    <canvas ref="overlay" />
  </div>
</template>

<style scoped>
.cad-raster { position: absolute; inset: 0; overflow: hidden; pointer-events: none; }
canvas { position: absolute; inset: 0; width: 100%; height: 100%; transform-origin: 0 0; }
</style>
