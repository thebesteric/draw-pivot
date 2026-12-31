<script setup lang="ts">
import { computed } from 'vue'
import { stageLabel } from '../utils/project'

const props = defineProps<{ stage: string; compact?: boolean }>()
// 评估与待补充属于同一环节。手动标记完成不代表图纸已定稿。
const steps = [
  { label: '上传资料', stages: ['awaiting_upload'] },
  { label: '资料评估', stages: ['assessing', 'waiting_input'] },
  { label: '设计绘图', stages: ['designing'] },
  { label: '审阅微调', stages: ['reviewing'] },
  { label: 'DWG 定稿', stages: ['finalized'] },
]
const current = computed(() => steps.findIndex(step => step.stages.includes(props.stage)))
</script>

<template>
  <span v-if="current >= 0" :class="['steps', { compact, waiting: stage === 'waiting_input' }]"
    :aria-hidden="compact || undefined" :aria-label="compact ? undefined : stageLabel(stage)">
    <span v-for="(step, index) in steps" :key="step.label" class="step"
      :class="{ reached: index < current || stage === 'finalized' }"
      :aria-current="index === current ? 'step' : undefined">
      <span v-if="!compact">{{ index + 1 }}. {{ step.label }}</span>
    </span>
  </span>
</template>

<style scoped>
.steps { display: flex; align-items: center; color: var(--muted); font-size: 12px; white-space: nowrap; }
.step { display: flex; align-items: center; }
.step + .step::before { content: ''; width: clamp(8px, 1.15vw, 22px); height: 1px; background: var(--line); margin: 0 5px; }
.step > span { padding: 4px 8px; border-radius: 4px; }
.step[aria-current] > span { background: var(--tint); color: var(--accent); font-weight: 600; }
.step.reached > span { background: var(--green-tint); color: var(--green); }
.compact { gap: 4px; margin-top: 10px; }
.compact .step { flex: 1; height: 3px; border-radius: 3px; background: var(--line); }
.compact .step::before { display: none; }
.compact .step[aria-current] { background: var(--accent); }
.compact.waiting .step[aria-current] { background: var(--amber); }
.compact .step.reached { background: var(--green); }
</style>
