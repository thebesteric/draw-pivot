<script setup lang="ts">
import { ref, watch } from 'vue'
import { FilePlus2, Send } from '@lucide/vue'
import { errorMessage, type Api, type Device } from '../api'

const props = defineProps<{ devices: Device[]; api: Api }>()
const emit = defineEmits<{ submitted: [] }>()
const target = ref('')
const source = ref<HTMLInputElement>()
const plan = ref<HTMLInputElement>()
const busy = ref(false)
const error = ref('')
const success = ref(false)

watch(() => props.devices, devices => {
  if (!devices.some(d => d.id === target.value)) {
    target.value = devices.find(d => d.online)?.id ?? devices[0]?.id ?? ''
  }
}, { immediate: true })

async function submit() {
  const dwg = source.value?.files?.[0]
  const json = plan.value?.files?.[0]
  if (busy.value || !target.value || !dwg || !json) return
  error.value = ''
  success.value = false
  busy.value = true
  try {
    if (dwg.size > 128 * 1024 * 1024) throw new Error('单份 DWG 上限为 128 MiB。')
    await props.api.submit(target.value, dwg, json)
    if (source.value) source.value.value = ''
    if (plan.value) plan.value.value = ''
    success.value = true
    emit('submitted')
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="card">
    <h2><FilePlus2 />新建绘图任务</h2>
    <form id="create" @submit.prevent="submit" @change="success = false; error = ''">
      <label for="target">执行设备</label>
      <select id="target" v-model="target" required :disabled="!devices.length || busy">
        <option v-if="!devices.length" value="">请先配对设备</option>
        <option v-for="d in devices" :key="d.id" :value="d.id">{{ d.name }}{{ d.online ? '' : ' · 离线' }}</option>
      </select>
      <label for="source">平面底图 <small>DWG · 最大 128 MiB</small></label>
      <input id="source" ref="source" type="file" accept=".dwg" required :disabled="busy" />
      <label for="plan">绘图计划 <small>JSON</small></label>
      <input id="plan" ref="plan" type="file" accept=".json" required :disabled="busy" />
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-else-if="success" role="status">已提交，请在绘图记录中查看进度。</p>
      <p v-else>首次测试请使用毫米制空白图和 examples/room.json。</p>
      <button id="submit" :disabled="busy || !target"><Send />{{ busy ? '正在提交…' : '提交到工作站' }}</button>
    </form>
  </section>
</template>
