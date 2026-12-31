<script setup lang="ts">
import { fontLabels } from '../types/cad'
import type { useCadDisplay } from '../composables/useCadDisplay'

const props = defineProps<{ display: ReturnType<typeof useCadDisplay> }>()
const emit = defineEmits<{ fit: [] }>()
const { hidden, solo, weights, linetypes, font, fonts, definitions, definitionCount, filtered, query,
  resetLayers, toggleLayer, isolate } = props.display

/** 恢复源图层或显示全部层后重新适配窗口，原件和标定保持不变。 */
function restore(all: boolean) {
  resetLayers()
  if (all) {
    hidden.value = new Set()
    definitions.value = true
  }
  emit('fit')
}
</script>

<template>
  <div class="layers">
    <div class="switches">
      <label><input v-model="linetypes" type="checkbox" /> 线型</label>
      <label><input v-model="weights" type="checkbox" /> 线宽</label>
      <label v-if="definitionCount"><input v-model="definitions" type="checkbox" /> 定义点</label>
    </div>
    <label class="family">中文字体
      <select v-model="font" class="field-control" aria-label="中文字体">
        <option value="">按原图自动映射</option>
        <option v-for="(label, key) in fontLabels" :key="key" :value="key">{{ label }}</option>
      </select>
    </label>
    <details v-if="fonts.length">
      <summary>字体映射 · {{ fonts.length }}</summary>
      <div v-for="item in fonts" :key="item.source" class="font-row">
        <span>{{ item.source }}</span>
        <span v-if="font">{{ fontLabels[font] }}（手动）</span>
        <span v-else>
          <template v-if="item.usage?.[0]">矢量 {{ item.usage[0] }} </template>
          <template v-if="item.usage?.[1]">替代矢量 {{ item.usage[1] }} </template>
          <template v-if="item.usage?.[2]">{{ fontLabels[item.family] }}{{ item.substitute ? '替代' : '本机' }} {{ item.usage[2] }}</template>
        </span>
      </div>
      <p>按文字段统计，线型文字按样式计数。无可用矢量字形时使用本机字体，字形和字距可能有差异。</p>
    </details>
    <div class="actions">
      <button @click="restore(true)">全部显示</button>
      <button @click="restore(false)">恢复原图层</button>
    </div>
    <input v-model="query" class="field-control" type="search" aria-label="搜索图层" placeholder="搜索图层名称" />
    <button v-if="solo" class="exit" @click="isolate(solo); emit('fit')">退出单独查看 · {{ solo }}</button>
    <div v-for="layer in filtered" :key="layer.name" class="layer-row">
      <label :title="layer.name">
        <input type="checkbox" :checked="solo ? solo === layer.name : !hidden.has(layer.name)"
          :aria-label="'显示图层 ' + layer.name" :disabled="!!solo" @change="toggleLayer(layer.name)" />
        <i :style="{ backgroundColor: layer.color }" :title="layer.color" />
        <span>
          <strong>{{ layer.name }}</strong>
          <small>{{ layer.count }} · {{ layer.linetype }} · {{ layer.weight_mm }} mm
            {{ layer.off ? '原图关闭' : '' }} {{ layer.frozen ? '冻结' : '' }} {{ layer.locked ? '锁定' : '' }}
          </small>
        </span>
      </label>
      <button :aria-label="'单独查看 ' + layer.name" :aria-pressed="solo === layer.name"
        :disabled="!layer.count" @click="isolate(layer.name); emit('fit')">{{ solo === layer.name ? '退出' : '单独' }}</button>
    </div>
    <p v-if="!filtered.length">没有匹配的图层</p>
  </div>
</template>

<style scoped>
.layers { font-size: 12px; }
.switches, .family, .layer-row, .actions, .font-row, label { display: flex; align-items: center; gap: 6px; }
.switches { flex-wrap: wrap; gap: 8px 20px; }
.family, .layer-row, .font-row { justify-content: space-between; }
.switches, .family, details, .actions { margin-block: 9px; }
summary, label, input { cursor: pointer; }
input[type=checkbox] { margin: 0; }
.field-control { --field-inset: 10px; height: 32px; }
input[type=search] { width: 100%; cursor: text; }
.font-row { margin-top: 6px; color: var(--muted); }
.font-row span:last-child { flex-shrink: 0; }
.layer-row { padding: 9px 0; border-bottom: 1px solid var(--line); }
.layer-row i { width: 11px; height: 11px; border-radius: 2px; border: 1px solid #80808060; flex-shrink: 0; }
.layer-row label, .layer-row span { min-width: 0; }
.layer-row strong { display: block; font-weight: 500; white-space: nowrap; text-overflow: ellipsis; overflow: hidden; }
.layer-row small { display: block; margin-top: 3px; color: var(--muted); }
.layers .actions button, .layers .exit, .layers .layer-row button { padding: 5px 7px; border-radius: 5px; color: var(--accent); font-size: 12px; flex-shrink: 0; }
.layers button:hover, .layers .actions button, .layers .exit, .layers button[aria-pressed=true] { background: var(--tint); }
.layers .exit { width: 100%; margin-top: 8px; }
.actions button { flex: 1; }
</style>
