<script setup lang="ts">
import type { GlyphRun } from '../types/cad'

defineProps<{ run: GlyphRun; height: number; width: number }>()
</script>

<template>
  <!-- 矢量字形沿源图 Y 轴向上绘制，不使用浏览器文本的反向缩放。 -->
  <g class="glyph-run" :transform="'scale(' + height * width + ' ' + height + ')'" style="display: var(--glyph-display, inline)">
    <use v-for="([index, x, y], i) in run" :key="i" :href="'#glyph-' + index" :x="x" :y="y" />
  </g>
</template>
