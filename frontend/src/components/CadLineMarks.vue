<script setup lang="ts">
import { visibleMarks } from '../utils/cadStyle'
import { computed, type Ref } from 'vue'
import type { EntityStyle, LineMark } from '../types/cad'

const { marks, pen, viewport, styleId } = defineProps<{
  marks: LineMark[]
  pen: EntityStyle
  styleId: number
  viewport: { view: Ref<number[] | undefined>; ratio: Ref<number>; linetypes: Ref<boolean> }
}>()

/** 只创建可辨认且与视口相交的标记，避免小比例浏览时生成上万个重复节点。 */
const visible = computed(() => {
  const box = viewport.view.value
  const ratio = viewport.ratio.value
  return box && viewport.linetypes.value ? visibleMarks(pen, marks, box, ratio) : []
})
</script>

<template>
  <g v-if="visible.length" class="line-marks" pointer-events="none">
    <use v-for="([index, x, y, angle], i) in visible" :key="i" :href="'#label-' + styleId + '-' + index"
      :transform="'translate(' + x + ' ' + y + ') rotate(' + angle + ')'" />
  </g>
</template>
