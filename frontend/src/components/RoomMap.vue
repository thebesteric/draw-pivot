<script setup lang="ts">
import { computed } from 'vue'
import type { RoomSummary } from '../api/room'
import type { Point } from '../types/cad'

const props = defineProps<{
  rooms: RoomSummary[]
  colors: Map<string, string>
  selected: Set<string>
  view: number[]
  ratio: number
}>()

/** 选择靠近房间中间的水平截线，使用最长室内区间中点，避免凹房间标签落在图外。 */
function anchor(points: Point[]) {
  const ys = points.map(p => p[1])
  const y = (Math.max(...ys) + Math.min(...ys)) / 2
  const xs: number[] = []
  points.forEach(([x1, y1], i) => {
    const [x2, y2] = points[(i + 1) % points.length]
    if ((y1 > y) !== (y2 > y)) xs.push(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
  })
  xs.sort((a, b) => a - b)
  let left = 0
  for (let i = 2; i < xs.length; i += 2) if (xs[i + 1] - xs[i] > xs[left + 1] - xs[left]) left = i
  return { x: (xs[left] + xs[left + 1]) / 2, y, span: xs[left + 1] - xs[left] }
}

const shapes = computed(() => props.rooms.map(room => {
  const points = room.shape.boundary
  const openings = room.shape.openings.map(opening => {
    const a = points[opening.edge]
    const b = points[(opening.edge + 1) % points.length]
    /** 按已确认的有向边相对距离还原洞口，不改变源图实体。 */
    function at(t: number) {
      return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]
    }
    return { a: at(opening.start), b: at(opening.end), kind: opening.kind }
  })
  return {
    id: room.id, name: room.shape.name, label: anchor(points), openings,
    points: points.map(p => p.join(',')).join(' '),
  }
}))
</script>

<template>
  <svg class="rooms-map" aria-label="已确认房间叠图" :viewBox="view.join(' ')">
    <g transform="scale(1 -1)">
      <g v-for="room in shapes" :key="room.id" :data-room="room.id" :style="{ color: colors.get(room.id) }">
        <polygon :points="room.points" stroke="currentColor" fill="currentColor" vector-effect="non-scaling-stroke"
          :stroke-width="selected.has(room.id) ? 4 : 2" :fill-opacity="selected.has(room.id) ? .24 : .11" />
        <line v-for="(o, i) in room.openings" :key="i" :x1="o.a[0]" :y1="o.a[1]" :x2="o.b[0]" :y2="o.b[1]"
          :stroke="o.kind === 'door' ? '#d65a13' : '#2362ce'" stroke-width="5" vector-effect="non-scaling-stroke" />
        <text v-if="room.label.span * ratio > 50" text-anchor="middle" dominant-baseline="middle"
          :transform="'translate(' + room.label.x + ' ' + room.label.y + ') scale(1 -1)'"
          :font-size="13 / ratio" :stroke-width="3 / ratio" fill="currentColor" stroke="white" paint-order="stroke">
          {{ room.name.slice(0, Math.floor(room.label.span * ratio / 14)) }}
        </text>
      </g>
    </g>
  </svg>
</template>

<style scoped>
.rooms-map { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; font-weight: 600; }
</style>
