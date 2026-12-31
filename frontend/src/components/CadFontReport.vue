<script setup lang="ts">
import { ref } from 'vue'
import { uploadFonts } from '../api/fonts'
import { useAuth } from '../stores/auth'
import type { FontDependency } from '../types/cad'

defineProps<{ fonts: FontDependency[]; count: number; systemOnly: boolean }>()
const emit = defineEmits<{ reload: []; system: [value: boolean]; uploaded: [messages: string[]] }>()
const input = ref<HTMLInputElement>()
const busy = ref(false)
const failures = ref<string[]>([])

/** 用户确认使用授权后一并登记到个人库，至少成功一项才重新解析图纸。 */
async function addFonts() {
  if (!input.value || busy.value) return
  const files = Array.from(input.value.files ?? [])
  input.value.value = ''
  if (!files.length || !window.confirm('确认有权在图纸预览中使用所选的 ' + files.length + ' 个字体文件？确认后将上传到我的字体库并重新解析图纸。')) return
  busy.value = true
  failures.value = []
  try {
    const batch = await uploadFonts(files, true, true)
    if (batch.added) emit('uploaded', batch.messages)
    else failures.value = batch.messages
  } finally {
    busy.value = false
  }
}

const auth = useAuth()
const labels = {
  available: '已匹配', missing: '未入库', disabled: '已停用', invalid: '文件异常',
  partial: '部分缺字', limit: '超出预算',
}
</script>

<template>
  <div v-if="fonts.length" class="font-report">
    <label><input type="checkbox" :checked="systemOnly" :disabled="busy"
      @change="emit('system', !systemOnly)" />仅用系统字体</label>
    <div class="controls">
      <input ref="input" hidden type="file" multiple accept=".shx,.ttf,.ttc,.otf" aria-label="选择个人字体" @change="addFonts" />
      <button type="button" :disabled="busy" @click="input?.click()">{{ busy ? '校验中…' : '上传个人字体' }}</button>
      <button type="button" :disabled="busy" @click="emit('reload')">重新检测</button>
    </div>
    <div v-if="failures.length" role="alert"><p v-for="(message, index) in failures" :key="index">{{ message }}</p></div>
    <details :open="count > 0">
      <summary>字体依赖 · {{ fonts.length }} 项 <strong v-if="count">{{ count }} 项待处理</strong></summary>
      <p v-if="count">未匹配的文字可能使用替代字体，字形和字距可能有差异。可上传同名授权字体，成功后自动重新检测。</p>
      <div v-for="font in fonts" :key="font.name" class="font">
        <div><b>{{ font.name }}</b><span :class="{ issue: font.status !== 'available' }">{{ labels[font.status] }}</span></div>
        <small><template v-if="font.scope_type">{{ font.scope_type === 'USER' ? '个人' : '系统' }} · </template>引用 {{ font.references }} 段<template v-if="font.browser_count"> · 本机显示 {{ font.browser_count }} 段</template>
          <template v-if="font.substitutes.length"> · 替代 {{ font.substitutes.join('、') }}</template>
        </small>
      </div>
    </details>
    <div class="controls">
      <a href="/my-fonts">我的字体库</a>
      <a v-if="auth.user?.is_admin" href="/admin/fonts">系统字体库</a>
    </div>
  </div>
</template>

<style scoped>
.font-report { border-block: 1px solid var(--line); margin-block: 12px; padding-block: 10px; }
summary, button { cursor: pointer; }
summary { font-weight: 600; }
strong, .issue { color: #a35607; margin-left: 5px; }
.font { padding-block: 5px; }
.font div, .controls { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
.font b { font-weight: 500; overflow-wrap: anywhere; }
.font span { flex-shrink: 0; }
small, p { font-size: 12px; color: var(--muted); line-height: 1.6; }
p { margin-block: 7px; }
.controls { margin-block: 10px; flex-wrap: wrap; }
label { display: flex; gap: 6px; align-items: center; cursor: pointer; }
p { overflow-wrap: anywhere; }
.font-report .controls button:disabled { opacity: .6; cursor: wait; }
.font-report .controls a, .font-report .controls button { color: var(--accent); font: inherit; }
.font-report .controls button { padding: 5px 10px; background: var(--tint); border-radius: 5px; border: 0; }
</style>
