<script setup lang="ts">
import { ref, watch } from 'vue'
import type { PlanRegion } from '../api/room'
import type { Bounds, Point } from '../types/cad'

const props = defineProps<{ region: PlanRegion; disabled: boolean }>()
const emit = defineEmits<{ confirm: [title: string | null]; fit: [bounds: Bounds] }>()
const title = ref('')
const reasons = {
  DUPLICATE: '多个平面的原图图名相同。请核对楼层和方案，同名合理可直接确认。',
  MISSING: '未找到可关联的图名。可填写名称，也可暂时留待核对。',
  AMBIGUOUS: '图名归属不明确，请查看原文后填写，暂不自动匹配。',
}

// 不沿用其他分区的编辑值，复核完成或撤回时同步显示服务端结果。
watch(() => props.region, region => {
  title.value = region.confirmed_title ?? region.title ?? ''
}, { immediate: true })

/** 按所在分区的尺度缩放到原图文字附近，不修改任何选框。 */
function locate([x, y]: Point) {
  const { min, max } = props.region.bounds
  const pad = Math.max(max[0] - min[0], max[1] - min[1]) / 4
  emit('fit', { min: [x - pad, y - pad], max: [x + pad, y + pad] })
}
</script>

<template>
  <div class="review">
    <p v-if="region.confirmed_title" class="confirmed">已确认图名 · {{ region.confirmed_title }}</p>
    <p v-else-if="region.title_issue" class="warning">{{ reasons[region.title_issue] }}</p>
    <div v-for="source in region.sources" :key="source.source" class="line">
      <span>原图 · {{ source.text }}</span>
      <button @click="locate(source.position)">定位原文</button>
    </div>
    <div class="line">
      <input v-model="title" aria-label="平面图名" placeholder="填写或修正图名" maxlength="80" :disabled="disabled" />
      <button :disabled="disabled || !title.trim() || title.trim() === region.confirmed_title" @click="emit('confirm', title.trim())">
        {{ region.confirmed_title ? '保存修正' : '确认图名' }}
      </button>
    </div>
    <div class="line">
      <small>仅保存项目图名，保留原图和分组。</small>
      <button v-if="region.confirmed_title" :disabled="disabled" @click="emit('confirm', null)">撤回确认</button>
    </div>
  </div>
</template>

<style scoped>
.review { font-size: 12px; overflow-wrap: anywhere; }
.line { display: flex; align-items: center; justify-content: space-between; gap: 6px; margin: 5px 0; }
.warning { color: #b94b19; }
.confirmed { color: var(--green); font-weight: 600; }
input { flex: 1; min-width: 0; padding: 6px; border: 1px solid var(--line); background: var(--surface); color: inherit; border-radius: 5px; }
button { white-space: nowrap; color: var(--accent); background: var(--wash); padding: 5px 8px; border-radius: 5px; cursor: pointer; }
button:disabled { opacity: .55; cursor: default; }
</style>
