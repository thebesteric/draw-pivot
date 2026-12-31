<script setup lang="ts">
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
  if (!box || !viewport.linetypes.value || pen.dashes.reduce((a, b) => a + b, 0) * ratio < 5) return []
  if (!pen.labels.some(label => label.height * ratio >= 2)) return []
  const [left, top, width, height] = box
  return marks.filter(([index, x, y]) => {
    const label = pen.labels[index]
    const pad = label.height * (1 + label.text.length * label.font.width)
    return label.height * ratio >= 2 && x >= left - pad && x <= left + width + pad
      && -y >= top - pad && -y <= top + height + pad
  })
})
</script>

<template>
  <g v-if="visible.length" class="line-marks" pointer-events="none">
    <use v-for="([index, x, y, angle], i) in visible" :key="i" :href="'#label-' + styleId + '-' + index"
      :transform="'translate(' + x + ' ' + y + ') rotate(' + angle + ')'" />
  </g>
</template>
