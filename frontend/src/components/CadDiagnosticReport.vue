<script setup lang="ts">
import { computed } from 'vue'
import MarkdownIt from 'markdown-it'
import type { DiagnosticObject, Drawing } from '../types/cad'
import { cadReportMarkdown, createCadReport, entityLabel, selectionNote } from '../utils/cadReport'

const props = defineProps<{
  drawing: Drawing
  filename: string
  unit: string
  scale?: number
  systemOnly: boolean
  locationHint: (item: DiagnosticObject) => string
}>()
const emit = defineEmits<{ locate: [item: DiagnosticObject] }>()
const report = computed(() => createCadReport(props.drawing, props.unit, props.scale, props.systemOnly))
// 只解析项目内置的说明模板。源图字段和服务端消息始终使用 Vue 文本插值。
const parser = new MarkdownIt('zero', { html: false, breaks: true }).enable(['emphasis', 'newline'])
const findings = computed(() => report.value.findings.map(item => ({ ...item, html: parser.renderInline(item.advice) })))

/** 使用面板当前快照导出，避免重新获取原件或触发 CAD 解析。 */
function download() {
  const markdown = cadReportMarkdown(props.filename, report.value)
  const link = document.createElement('a')
  link.href = URL.createObjectURL(new Blob([markdown], { type: 'text/markdown;charset=utf-8' }))
  link.download = props.filename.replace(/\.dwg$/i, '') + '-图纸诊断报告.md'
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 30000)
}
</script>

<template>
  <section class="diagnostic" aria-label="图纸诊断报告">
    <div class="heading">
      <strong>诊断结果</strong>
      <button type="button" @click="download">导出 Markdown</button>
    </div>
    <article v-for="(item, index) in findings" :key="index" :data-level="item.level">
      <h4><span>{{ item.level }}</span>{{ item.title }}</h4>
      <p v-html="item.html" />
      <table v-if="item.detail" :aria-label="item.detail.title">
        <thead><tr><th v-for="header in item.detail.headers" :key="header">{{ header }}</th></tr></thead>
        <tbody>
          <tr v-for="row in item.detail.rows" :key="row[0]"><td>{{ row[0] }}</td><td>{{ row[1] }}</td></tr>
        </tbody>
      </table>
      <details v-for="[label, objects] in item.groups" :key="label">
        <summary>{{ label }} · {{ objects.length }} 条明细</summary>
        <div v-for="(obj, i) in objects" :key="i" class="object">
          <div>{{ entityLabel(obj.kind) }} · #{{ obj.path }}</div>
          <div>顶层 #{{ obj.handle }} · 图层 {{ obj.layers.join(' → ') }}</div>
          <span v-if="locationHint(obj)">{{ locationHint(obj) }}</span>
          <button v-else type="button" @click="emit('locate', obj)">
            {{ obj.location === 'entity' ? '定位图元' : '查看范围' }} #{{ obj.path }}
          </button>
        </div>
      </details>
      <p v-if="item.omitted">另有 {{ item.omitted }} 条明细未列出，已计入汇总。</p>
    </article>
    <slot name="fonts" />
    <strong>基础信息</strong>
    <dl>
      <template v-for="[key, value] in report.facts" :key="key">
        <dt>{{ key }}</dt><dd>{{ value }}</dd>
      </template>
    </dl>
    <slot name="definitions" />
    <p class="note">{{ selectionNote }}</p>
    <details v-for="table in report.tables" :key="table.title">
      <summary :class="{ normal: table.normal }">{{ table.title }}</summary>
      <table :aria-label="table.title">
        <thead><tr><th v-for="header in table.headers" :key="header">{{ header }}</th></tr></thead>
        <tbody>
          <tr v-for="row in table.rows" :key="row[0]">
            <td v-for="(cell, index) in row" :key="index">{{ cell }}</td>
          </tr>
        </tbody>
      </table>
      <p v-if="table.note" class="note">{{ table.note }}</p>
    </details>
  </section>
</template>

<style scoped>
.diagnostic { font-size: 13px; line-height: 1.6; font-variant-numeric: tabular-nums; }
.heading { display: flex; align-items: center; justify-content: space-between; margin: 4px 0 8px; gap: 4px; flex-wrap: wrap; }
.heading button { color: var(--accent); background: var(--tint); padding: 4px 8px; border-radius: 5px; }
.object { padding: 6px 0; font-size: 12px; }
.object + .object { border-top: 1px dashed var(--line); }
.object span { color: var(--tone); }
.object button { padding: 5px 8px; background: var(--surface); color: var(--accent); border-radius: 5px; margin-top: 4px; }
article { --tone: #305f8b; --fill: #edf4fa; margin-bottom: 10px; padding: 9px 11px; border-radius: 6px; background: var(--fill); }
article[data-level="错误"] { --tone: #a22b25; --fill: #fcecea; }
article[data-level="警告"] { --tone: var(--amber); --fill: var(--amber-tint); }
h4 { display: flex; align-items: baseline; gap: 7px; margin: 0 0 4px; font-size: inherit; font-weight: 600; }
h4 span { flex-shrink: 0; padding: 0 5px; border-radius: 4px; color: white; background: var(--tone); font-size: 11px; }
p { margin: 0; }
p :deep(strong) { font-weight: 600; }
dl { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 5px 16px; margin: 8px 0; }
dt, .note { color: var(--muted); }
dd { margin: 0; }
.note { margin: 6px 0 12px; font-size: 12px; }
details { border-top: 1px solid var(--line); }
summary { padding: 10px 0; font-weight: 600; cursor: pointer; }
summary.normal { color: var(--green); }
table { width: 100%; border-collapse: collapse; font-size: 12px; margin-bottom: 8px; }
article table { margin: 6px 0 0; }
th, td { padding: 5px 4px; text-align: right; white-space: nowrap; }
th:first-child, td:first-child { text-align: left; white-space: normal; }
th { background: var(--wash); font-weight: 600; }
td { border-bottom: 1px solid var(--line); }
</style>
