<script setup lang="ts">
import { computed } from 'vue'
import type { RoomWall } from '../api/room'

const props = defineProps<{
  view: number[]
  walls: RoomWall[]
  picking: boolean
  selected?: string
}>()
const emit = defineEmits<{ select: [source: string]; cancel: [] }>()
// 按整个实例高亮，避免误以为只排除了多段线的一条边。
const visible = computed(() => props.picking ? props.walls : props.walls.filter(w => w.source === props.selected))
</script>

<template>
  <svg class="wall-picker" :viewBox="view.join(' ')" :aria-label="picking ? '选择误分层图元' : '待复核图元'">
    <g transform="scale(1 -1)" fill="none" stroke-linecap="round">
      <g v-for="(wall, i) in visible" :key="i" :data-source="wall.source">
        <line v-if="picking" class="hit" :x1="wall.start[0]" :y1="wall.start[1]" :x2="wall.end[0]" :y2="wall.end[1]"
          vector-effect="non-scaling-stroke" @click.stop="emit('select', wall.source)" />
        <line class="mark" :x1="wall.start[0]" :y1="wall.start[1]" :x2="wall.end[0]" :y2="wall.end[1]"
          vector-effect="non-scaling-stroke" :stroke="picking ? '#2563a9' : '#c03456'" :stroke-width="picking ? 2 : 4" />
      </g>
    </g>
  </svg>
  <div v-if="picking" class="pick-tip" role="status">
    <span>点选蓝色墙线，核对整条图元</span>
    <button @click="emit('cancel')">取消选取</button>
  </div>
</template>

<style scoped>
.wall-picker { position: absolute; inset: 0; width: 100%; height: 100%; pointer-events: none; }
.hit { stroke: transparent; stroke-width: 14; pointer-events: stroke; cursor: pointer; }
.hit:hover + .mark { stroke: #c03456; stroke-width: 4; }
.pick-tip { position: absolute; top: 10px; left: 50%; transform: translateX(-50%); display: flex; align-items: center;
  gap: 10px; padding: 8px 12px; width: max-content; max-width: 95%; border-radius: 6px; background: var(--surface);
  color: var(--ink); box-shadow: 0 2px 12px #29292326; font-size: 13px; }
.pick-tip button { padding: 6px 10px; border-radius: 5px; background: var(--tint); color: var(--accent); white-space: nowrap; }
</style>
