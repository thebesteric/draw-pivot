<script setup lang="ts">
import { computed, ref } from 'vue'
import type { RoomResult, RoomShape } from '../api/room'
import type { Point } from '../types/cad'

const props = defineProps<{
  result: RoomResult
  shape: RoomShape
  view: number[]
  ratio: number
  editable: boolean
  tracing: boolean
  walls: boolean
  corner: number
}>()
const emit = defineEmits<{ change: [index: number, point: Point]; select: [index: number] }>()
const canvas = ref<SVGSVGElement>()
let drag: { id: number; index: number } | undefined
const size = computed(() => 1 / (props.ratio || 1))
const segments = computed(() => props.shape.openings.flatMap((o, i) => {
  const points = props.shape.boundary
  const a = points[o.edge]
  const b = points[(o.edge + 1) % points.length]
  if (!a || !b) return []
  /** 使用同一有向墙边计算门窗在源坐标上的位置。 */
  function at(t: number) {
    return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]
  }
  return [{ i, kind: o.kind, a: at(o.start), b: at(o.end) }]
}))

/** 将光标反算到源坐标，拖动限制在已选取的范围内。 */
function change(event: PointerEvent, index: number) {
  const inverse = canvas.value?.getScreenCTM()?.inverse()
  if (!inverse || !props.editable) return
  const p = new DOMPoint(event.clientX, event.clientY).matrixTransform(inverse)
  const { min, max } = props.result.scope.selection
  emit('change', index, [Math.max(min[0], Math.min(p.x, max[0])), Math.max(min[1], Math.min(-p.y, max[1]))])
}

/** 指针捕获使跨越其他顶点的拖动始终修改原顶点。 */
function start(event: PointerEvent, index: number) {
  if (!props.editable || props.tracing || event.button !== 0) return
  canvas.value?.setPointerCapture(event.pointerId)
  drag = { id: event.pointerId, index }
  emit('select', index)
}

/** 普通平移、滚轮缩放仍交给底图处理。 */
function move(event: PointerEvent) {
  if (drag?.id === event.pointerId) change(event, drag.index)
}
</script>

<template>
  <svg ref="canvas" class="room-overlay" aria-label="房间校正叠图" :viewBox="view.join(' ')"
    @pointermove="move" @lostpointercapture="drag = undefined" @pointercancel="drag = undefined">
    <g transform="scale(1 -1)">
      <g v-if="walls" stroke="#3d70cb" opacity=".8">
        <line v-for="(wall, i) in result.walls" :key="i" :x1="wall.start[0]" :y1="wall.start[1]"
          :x2="wall.end[0]" :y2="wall.end[1]" vector-effect="non-scaling-stroke" stroke-width="2" />
      </g>
      <polygon v-if="shape.boundary.length" :points="shape.boundary.map(p => p.join(',')).join(' ')"
        fill="#10af8322" stroke="#00866a" stroke-width="3" vector-effect="non-scaling-stroke" />
      <path v-if="result.scope.seed && !tracing" d="M0 -6L6 0 0 6 -6 0Z" aria-label="原始点选位置"
        :transform="'translate(' + result.scope.seed.join(' ') + ') scale(' + size + ')'"
        fill="#006b57" stroke="white" stroke-width="1.5" />
      <line v-for="seg in segments" :key="seg.i" :x1="seg.a[0]" :y1="seg.a[1]" :x2="seg.b[0]" :y2="seg.b[1]"
        :stroke="seg.kind === 'door' ? '#d65a13' : '#2362ce'" stroke-width="7" vector-effect="non-scaling-stroke" />
      <g v-for="(p, i) in shape.boundary" :key="i" :transform="'translate(' + p.join(' ') + ') scale(' + size + ' ' + -size + ')'">
        <circle :r="corner === i ? 8 : 6" stroke="#006b57" stroke-width="2" :fill="corner === i ? '#90f2d6' : 'white'"
          :class="{ handle: editable && !tracing }" @pointerdown.prevent="start($event, i)" />
        <text x="9" y="-6" font-size="12" font-weight="bold" stroke="white" stroke-width="3" paint-order="stroke" fill="#154b40">{{ i + 1 }}</text>
      </g>
      <rect v-if="tracing" class="trace" fill="transparent" :x="result.scope.selection.min[0]" :y="result.scope.selection.min[1]"
        :width="result.scope.selection.max[0] - result.scope.selection.min[0]"
        :height="result.scope.selection.max[1] - result.scope.selection.min[1]" @pointerdown.prevent="change($event, shape.boundary.length)" />
    </g>
  </svg>
</template>

<style scoped>
.room-overlay { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; touch-action: none; }
.handle, .trace { pointer-events: all; cursor: move; }
.trace { cursor: crosshair; }
</style>
