<script setup lang="ts">
import { computed, ref } from 'vue'
import MarkdownIt from 'markdown-it'

const props = defineProps<{ text: string }>()
const original = ref(false)
// 项目资料来自用户上传。禁止原始 HTML 和自动加载图片，避免预览时向外站泄露浏览行为。
const parser = new MarkdownIt({ html: false })
/** 仅允许用户主动打开完整的网页链接，避免相对路径跳转至站内接口。 */
parser.validateLink = url => /^https?:\/\//i.test(url)
/** 图片仅呈现转义后的替代文字，原始地址可在原文中查看。 */
parser.renderer.rules.image = (tokens, index) => parser.utils.escapeHtml(tokens[index].content || '图片')
/** 在独立标签页打开链接，保留当前选中的资料与工作台草稿。 */
parser.renderer.rules.link_open = (tokens, index, options, _, renderer) => {
  tokens[index].attrSet('target', '_blank')
  tokens[index].attrSet('rel', 'noopener noreferrer')
  return renderer.renderToken(tokens, index, options)
}
/** 将宽表格的横向滚动限制在表格区域，正文保持原有宽度。 */
parser.renderer.rules.table_open = () => '<div class="markdown-table"><table>'
/** 同时结束表格与滚动容器。 */
parser.renderer.rules.table_close = () => '</table></div>'
const rendered = computed(() => parser.render(props.text))
</script>

<template>
  <div class="markdown-tools">
    <span>Markdown</span>
    <div role="group" aria-label="Markdown 显示方式">
      <button :aria-pressed="!original" @click="original = false">预览</button>
      <button :aria-pressed="original" @click="original = true">原文</button>
    </div>
  </div>
  <div :key="String(original)" class="markdown-scroll">
    <pre v-if="original" class="paper source">{{ text }}</pre>
    <article v-else class="paper" aria-label="Markdown 预览" v-html="rendered" />
  </div>
</template>

<style scoped>
.markdown-tools {
  display: flex; align-items: center; justify-content: space-between; padding: 6px 14px;
  font-size: 12px; color: var(--muted); border-bottom: 1px solid var(--line);
}
.markdown-tools div { display: flex; gap: 2px; padding: 3px; border-radius: 5px; background: var(--wash); }
.markdown-tools button { padding: 5px 12px; border-radius: 3px; }
.markdown-tools button:hover { color: var(--accent); }
.markdown-tools button[aria-pressed=true] {
  background: var(--surface); color: var(--accent); font-weight: 600; box-shadow: 0 1px 3px #28170413;
}
.markdown-scroll { container-type: inline-size; flex: 1; overflow: auto; background: var(--wash); }
.paper {
  width: min(calc(100% - 36px), 780px); min-height: calc(100% - 36px); margin: 18px auto;
  padding: clamp(16px, 5cqw, 42px); overflow-wrap: anywhere; font-size: 14px; line-height: 1.85;
  background: var(--surface); box-shadow: 0 2px 8px #54432c0c, 0 0 0 1px #43372410;
}
.paper :deep(:is(h1,h2,h3,h4,h5,h6)) { display: block; font-size: 16px; font-weight: 600; line-height: 1.45; margin: 1.25em 0 .5em; }
.paper :deep(h1) { font: 600 clamp(22px, 5cqw, 28px)/1.4 var(--serif); }
.paper :deep(h2) { font-size: 18px; }
.paper :deep(p) { color: inherit; font: inherit; margin: .75em 0; }
.paper > :deep(:first-child) { margin-top: 0; }
.paper :deep(blockquote) {
  margin: 16px 0; padding: 1px 14px; background: #faf3ec; border-left: 3px solid var(--accent); color: #6f4833;
}
.paper :deep(:is(ul,ol)) { padding-left: 1.6em; }
.paper :deep(li::marker), .workbench .paper :deep(a) { color: var(--accent); }
.workbench .paper :deep(a) { text-decoration: underline; text-underline-offset: 3px; }
.paper :deep(.markdown-table) { overflow-x: auto; }
.paper :deep(table) { width: 100%; border-collapse: collapse; font-size: 13px; }
.paper :deep(:is(th,td)) { padding: 7px 12px; border: 1px solid var(--line); text-align: left; min-width: 6em; }
.paper :deep(th) { background: var(--wash); }
.paper :deep(code) { background: var(--wash); border-radius: 3px; padding: 2px 4px; }
.paper :deep(pre) { padding: 12px; background: var(--wash); overflow-x: auto; }
.paper :deep(pre code) { padding: 0; }
.source { white-space: pre-wrap; font: 13px/1.8 Consolas, monospace; }
@container (max-width: 420px) {
  .paper { width: calc(100% - 20px); margin: 10px auto; min-height: calc(100% - 20px); }
  .paper :deep(:is(th,td)) { padding: 5px 7px; min-width: 5em; }
}
</style>
