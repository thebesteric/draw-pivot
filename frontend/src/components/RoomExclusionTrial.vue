<script setup lang="ts">
import { computed } from 'vue'
import type { ExclusionTrial, TrialProfile } from '../api/room'
import { issueLabels, notices } from '../utils/roomMessages'

const props = defineProps<{ trial: ExclusionTrial; source: string }>()
const outcomes = {
  candidate: '试算已闭合，请对照原图确认物件用途。',
  structure: '附近有墙柱、门窗或房名证据，已跳过试算，请人工核对。',
  limit: '排除清单已满，未试算。',
  conflict: '仍有冲突，暂不能确认排除。请人工核对。',
  changed: '外轮廓或门窗发生变化，请人工核对。',
  unavailable: '无法可靠比较边界，已保留原始结果。',
}

/** 用不同占位区分无候选、无原面积与实际没有洞口。 */
function measurements(profile: TrialProfile | null) {
  if (!profile) return ['—', '—', '—', '—']
  return [
    profile.corners + ' 个角点',
    profile.area_mm2 == null ? '无原面积' : +(profile.area_mm2 / 1e6).toFixed(6) + ' m²',
    widths(profile.doors_mm), widths(profile.windows_mm),
  ]
}

/** 按宽度逐个展示门窗，保留同宽的多个洞口。 */
function widths(values: number[]) {
  return values.length ? values.map(n => +n.toFixed(2)).join('、') + ' mm' : '无'
}

const before = computed(() => measurements(props.trial.before))
const after = computed(() => measurements(props.trial.after))
</script>

<template>
  <section class="trial" aria-label="家具排除试算">
    <strong>排除试算 · {{ source }}</strong>
    <table v-if="trial.before">
      <thead><tr><th>对比</th><th>原始</th><th>试算后</th></tr></thead>
      <tbody>
        <tr v-for="(label, i) in ['外轮廓', '净面积', '门宽', '窗宽']" :key="label">
          <th scope="row">{{ label }}</th><td>{{ before[i] }}</td><td>{{ after[i] }}</td>
        </tr>
      </tbody>
    </table>
    <p v-if="trial.before && !trial.after">未得到有效边界和面积，无法比较门窗。</p>
    <p v-if="trial.after">
      外轮廓{{ trial.boundary_changed ? '有变化' : '不变' }}，门窗{{ trial.openings_changed ? '有变化' : '不变' }}。
      <template v-if="trial.before?.area_mm2 == null">无原面积可比。</template>
    </p>
    <p :class="trial.status === 'candidate' ? 'candidate' : 'caution'">{{ outcomes[trial.status] }}</p>
    <p v-if="trial.blocking_source">关联图元 {{ trial.blocking_source }}</p>
    <p v-for="(issue, i) in trial.issues" :key="i">
      {{ issueLabels[issue.code] }}<template v-if="issue.sources.length"> · {{ issue.sources.join('、') }}</template>
    </p>
    <p v-for="code in trial.notices" :key="code">{{ notices[code] ?? '请继续人工核对。' }}</p>
  </section>
</template>

<style scoped>
.trial { background: var(--surface); color: var(--ink); border: 1px solid var(--line); border-radius: 6px; margin: 7px 0; padding: 8px; }
table { width: 100%; table-layout: fixed; border-collapse: collapse; font-variant-numeric: tabular-nums; margin-block: 4px; }
th, td { font-size: 12px; padding: 4px 2px; border-bottom: 1px solid var(--line); text-align: right; }
th:first-child { width: 46px; text-align: left; }
p { margin: 4px 0 0; }
.candidate { color: var(--green); }
.caution { color: var(--amber); }
</style>
