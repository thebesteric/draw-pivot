<script setup lang="ts">
import { ref } from 'vue'
import { ElIcon, ElTooltip } from 'element-plus'
import { Warning } from '@element-plus/icons-vue'
import { categories, type Category } from '../types/workspace'

defineProps<{ category: Category; offset?: number }>()

const hints = {
  main_dwg: ['作为设计与审图的底图，用来核对空间布局、尺寸和位置。', '原始测绘图、平面布置图（DWG）'],
  document: ['记录项目的设计要求、材料规格和施工做法，供设计时查阅。', '设计说明、需求书、材料清单'],
  render: ['展示空间氛围、色彩与材质搭配。尺寸请以图纸和复尺记录为准。', '客厅效果图、餐厅渲染图'],
  supplement: ['补齐缺失信息或回应具体疑问，可上传文档、照片或 DWG 图纸。', '现场复尺记录、节点照片、补充图纸'],
} satisfies Record<Category, [string, string]>

const popperOptions = { modifiers: [{ name: 'preventOverflow', options: { padding: 12 } }] }
// 根据本次指针选择触发方式，避免触摸结束后的模拟鼠标移出事件关闭浮层。
const touch = ref(false)
</script>

<template>
  <ElTooltip :trigger="touch ? 'click' : ['hover', 'focus']" placement="right" effect="light" popper-class="material-tip"
    :offset="touch ? 12 : offset" :popper-options="popperOptions" :fallback-placements="['top', 'bottom', 'left']"
    :show-after="touch ? 0 : 100" :hide-after="80" :persistent="false">
    <template #content>
      <strong>{{ categories[category] }}的用途</strong>
      <p>{{ hints[category][0] }}</p>
      <small>例如，{{ hints[category][1] }}</small>
    </template>
    <button type="button" class="material-hint" :aria-label="categories[category] + '的用途'"
      @pointerenter="touch = $event.pointerType === 'touch'" @click.stop>
      <ElIcon><Warning /></ElIcon>
    </button>
  </ElTooltip>
</template>

<style>
.workspace button.material-hint, .project-dialog button.material-hint {
  display: inline-grid; place-items: center; width: 28px; height: 28px; flex: none;
  border: 0; border-radius: 50%; background: transparent; color: var(--muted); cursor: help; padding: 0;
}
.material-hint .el-icon { font-size: 16px; }
.workspace button.material-hint:is(:hover, :focus), .project-dialog button.material-hint:is(:hover, :focus) {
  color: var(--accent); background: var(--tint);
}
.material-tip.el-popper.is-light {
  --el-bg-color-overlay: var(--surface);
  --el-border-color-light: var(--line);
  width: min(275px, calc(100vw - 32px)); padding: 14px 16px; border-radius: 8px;
  color: var(--ink); box-shadow: 0 8px 28px #3424171c; font-size: 13px; line-height: 1.65;
}
.material-tip strong { display: block; padding-bottom: 8px; border-bottom: 1px solid var(--line); }
.material-tip strong::before {
  content: ''; display: inline-block; width: 3px; height: 12px; background: var(--accent);
  border-radius: 2px; margin-right: 8px; vertical-align: -1px;
}
.material-tip p { font: inherit; color: inherit; margin: 8px 0 4px; }
.material-tip small { font-size: 12px; color: var(--muted); }
@media (pointer: coarse) {
  .workspace button.material-hint, .project-dialog button.material-hint { width: 40px; height: 40px; }
}
</style>
