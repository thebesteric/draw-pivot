<script setup lang="ts">
import { fontFamilies, isDefinitionPoint, type CadEntity, type Drawing } from '../types/cad'

import CadLineMarks from './CadLineMarks.vue'
import CadGlyphRun from './CadGlyphRun.vue'

const { drawing, viewport } = defineProps<{ drawing: Drawing; viewport: InstanceType<typeof CadLineMarks>['$props']['viewport'] }>()

// 每组样式只计算一次。线宽按 96 dpi 近似转换，小于半像素的细线保证可见。
const pens = drawing.styles.map(({ color, weight_mm, dashes, font }, id) => ({
  display: 'var(--show-' + id + ', inline)',
  '--ink-native': color,
  '--mm': Math.max(0.55, weight_mm * 96 / 25.4) + 'px',
  '--pattern': dashes.length ? 'var(--dash-' + id + ', none)' : 'none',
  strokeLinecap: dashes.includes(0) ? 'round' as const : undefined,
  fontFamily: font ? 'var(--font-override, ' + fontFamilies[font.family] + ')' : undefined,
  fontWeight: font?.bold ? 700 : undefined,
  fontStyle: font?.italic ? 'italic' : undefined,
}))

/** 竖排回退时按字格中心放置每列，与服务端使用同一附着点和列距。 */
function columns(entity: CadEntity) {
  const lines = entity.text?.split('\n') ?? []
  const style = drawing.styles[entity.style_id].font!
  const width = 1 + (lines.length - 1) * 1.25
  const height = lines.reduce((max, line) => Math.max(max, Array.from(line).length), 0)
  const left = { start: 0, middle: -width / 2, end: -width }[style.anchor]
  const top = { alphabetic: -1, central: -height / 2, 'text-before-edge': 0, 'text-after-edge': -height }[style.baseline]
  return lines.map((line, index) => ({ line, x: left + (lines.length - index - 1) * 1.25 + 0.5 + 'em', y: top + 'em' }))
}

/** 多行文字按附着点调整首行位置，其余行按同一行距向下排列。 */
function offset(entity: CadEntity) {
  const lines = entity.text?.split('\n').length ?? 1
  const baseline = drawing.styles[entity.style_id].font?.baseline
  const distance = (lines - 1) * 1.25
  return (baseline === 'central' ? -distance / 2 : baseline === 'text-after-edge' ? -distance : 0) + 'em'
}

/** 图案线已有裁剪结果，空结果只描轮廓。遮罩与实体填充均使用闭合面。 */
function pathStyle(entity: CadEntity) {
  switch (entity.kind) {
    case 'WIPEOUT': return 'wipeout'
    case 'SOLID':
    case 'TRACE': return 'solid'
    case 'HATCH': return Object.hasOwn(drawing.patterns, entity.id) ? 'pattern' : 'solid'
    case 'POINT': return isDefinitionPoint(entity) ? 'point definition-point' : 'point'
    case 'CIRCLE':
    case 'ARC':
    case 'ELLIPSE': return 'curve'
    default: return ''
  }
}
</script>

<template>
  <g>
    <defs>
      <path v-for="(glyph, id) in drawing.glyphs" :key="'glyph-' + id" :id="'glyph-' + id" :d="glyph.path"
        :style="glyph.filled ? { fill: 'currentColor', stroke: 'none' } : { fill: 'none', stroke: 'currentColor', strokeWidth: 0.045, strokeLinecap: 'round' }" />
      <template v-for="(pen, id) in drawing.styles" :key="id">
        <g v-for="(label, index) in pen.labels" :id="'label-' + id + '-' + index" :key="index">
          <CadGlyphRun v-if="drawing.runs['label-' + id + '-' + index]" :run="drawing.runs['label-' + id + '-' + index]"
            :height="label.height" :width="label.font.width" />
          <text :font-size="label.height" :transform="'scale(' + label.font.width + ' -1)'"
            :style="{ fontFamily: 'var(--font-override, ' + fontFamilies[label.font.family] + ')',
              display: drawing.runs['label-' + id + '-' + index] ? 'var(--fallback-display, none)' : undefined }">{{ label.text }}</text>
        </g>
      </template>
      <linearGradient v-for="(gradient, id) in drawing.gradients" :id="'paint-' + id" :key="id"
        gradientUnits="userSpaceOnUse" :x1="gradient.start[0]" :y1="gradient.start[1]"
        :x2="gradient.end[0]" :y2="gradient.end[1]">
        <stop offset="0" :stop-color="gradient.first" />
        <stop offset="1" :stop-color="gradient.last" />
      </linearGradient>
    </defs>
    <!-- 按后端返回的 CAD 重绘顺序交错绘制路径与文字，遮罩只挡住先前的图形。 -->
    <template v-for="entity in drawing.entities" :key="entity.id">
      <path v-if="entity.path" :id="'cad-' + entity.id" :data-entity="entity.id" :data-layer="entity.layer"
        :style="pens[entity.style_id]"
        :class="pathStyle(entity)" :d="drawing.patterns[entity.id] || entity.path"
        :fill="drawing.gradients[entity.id] ? 'url(#paint-' + entity.id + ')' : undefined"
        fill-rule="evenodd" vector-effect="non-scaling-stroke" />
      <g v-else :id="'cad-' + entity.id" :data-entity="entity.id" :data-layer="entity.layer"
        :style="pens[entity.style_id]" :transform="'translate(' + entity.bounds.min.join(' ') + ') rotate(' + entity.angle + ')'">
        <CadGlyphRun v-if="drawing.runs[entity.id]" :run="drawing.runs[entity.id]" :height="entity.height ?? 1"
          :width="drawing.styles[entity.style_id].font?.width ?? 1" />
        <text v-if="drawing.styles[entity.style_id].font?.vertical" writing-mode="vertical-rl" text-orientation="upright"
          dominant-baseline="central" :font-size="entity.height ?? undefined"
          :style="{ display: drawing.runs[entity.id] ? 'var(--fallback-display, none)' : undefined }"
          :transform="'scale(' + (drawing.styles[entity.style_id].font?.width ?? 1) + ' -1)'">
          <tspan v-for="(column, index) in columns(entity)" :key="index" :x="column.x" :y="column.y">{{ column.line || ' ' }}</tspan>
        </text>
        <text v-else :text-anchor="drawing.styles[entity.style_id].font?.anchor"
          :dominant-baseline="drawing.styles[entity.style_id].font?.baseline"
          :style="{ display: drawing.runs[entity.id] ? 'var(--fallback-display, none)' : undefined }"
          :transform="'scale(' + (drawing.styles[entity.style_id].font?.width ?? 1) + ' -1)'"
          :font-size="entity.height ?? undefined">
          <tspan v-for="(line, index) in entity.text?.split('\n')" :key="index" x="0"
            :dy="index ? '1.25em' : offset(entity)">{{ line || ' ' }}</tspan>
        </text>
      </g>
      <CadLineMarks v-if="drawing.line_marks[entity.id]" :style="pens[entity.style_id]" :data-layer="entity.layer"
        :viewport="viewport" :marks="drawing.line_marks[entity.id]" :pen="drawing.styles[entity.style_id]" :style-id="entity.style_id" />
    </template>
  </g>
</template>

<style scoped>
[data-entity], .line-marks { color: var(--highlight, #353631); }
.curve { color: var(--highlight, #096857); }
path { stroke: currentColor; stroke-width: var(--weight, 1.65); stroke-linejoin: round; }
path:not(.solid, .wipeout) { fill: none; }
path[data-entity]:not(.point, .pattern, .solid, .wipeout) { stroke-dasharray: var(--pattern); }
.solid, .wipeout { stroke: var(--highlight, none); }
.solid:not([fill]) { fill: currentColor; }
.wipeout { fill: var(--cad-paper); }
.pattern { stroke-linecap: round; stroke-width: var(--weight, 1); }
.point { stroke-linecap: round; stroke-width: 2.5; }
.definition-point { color: var(--highlight, #a34626); }
text { fill: currentColor; white-space: pre; }
</style>
