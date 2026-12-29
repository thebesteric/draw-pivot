<script setup lang="ts">
import { onUnmounted, ref, watch } from 'vue'
import { Monitor, Plus, Unlink, X } from '@lucide/vue'
import { errorMessage, type Api, type Device } from '../api'

const props = defineProps<{ devices: Device[]; api: Api }>()
const emit = defineEmits<{ changed: [] }>()
const server = import.meta.env.DEV ? 'http://127.0.0.1:8765' : window.location.origin
const code = ref('')
const error = ref('')
const busy = ref(false)
const newlyPaired = ref('')
let expiry: number | undefined

watch(() => props.devices, (current, previous) => {
  const added = current.find(d => !previous.some(old => old.id === d.id))
  if (code.value && added) {
    hideCode()
    newlyPaired.value = added.id
  }
  if (!current.some(d => d.id === newlyPaired.value && !d.online)) newlyPaired.value = ''
})

async function pair() {
  error.value = ''
  newlyPaired.value = ''
  busy.value = true
  try {
    code.value = await props.api.pair()
    expiry = window.setTimeout(() => { code.value = '' }, 300000)
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    busy.value = false
  }
}

function hideCode() {
  window.clearTimeout(expiry)
  code.value = ''
}
onUnmounted(hideCode)

async function revoke(device: Device) {
  if (!window.confirm('确定解绑「' + device.name + '」？已领取的本地任务可能继续运行。')) return
  error.value = ''
  busy.value = true
  try {
    await props.api.revoke(device.id)
    emit('changed')
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="card">
    <div class="row">
      <h2><Monitor />我的设备</h2>
      <button v-if="!code" id="pair" class="secondary" :disabled="busy" @click="pair"><Plus />配对设备</button>
      <button v-else class="quiet" @click="hideCode"><X />收起</button>
    </div>
    <p v-if="error" role="alert">{{ error }}</p>
    <div v-if="code" class="pairing">
      <small>一次性配对码 · 5 分钟内有效</small>
      <code id="code">{{ code }}</code>
      <p>在 CAD 电脑上的项目根目录运行以下命令，按提示粘贴配对码。</p>
      <code>uv run --frozen python -m backend.connector pair --server {{ server }}</code>
    </div>
    <div v-else-if="newlyPaired" class="pairing">
      <b>设备已配对</b>
      <p>在 CAD 电脑上运行以下命令，启动连接器。</p>
      <code>uv run --frozen python -m backend.connector run --server {{ server }}</code>
    </div>
    <div v-else-if="!devices.length" class="empty">
      <Monitor :size="32" />
      <b>还没有配对设备</b>
      <p>点击「配对设备」，将安装了 AutoCAD 的电脑连接到工作区。</p>
    </div>
    <article v-for="device in devices" :key="device.id">
      <div class="row">
        <b>{{ device.name }}</b>
        <span class="tag" :class="{ good: device.online }">{{ device.online ? '连接器在线' : '连接器离线' }}</span>
      </div>
      <template v-if="device.environment">
        <p>{{ device.environment.system }} / {{ device.environment.engine }} ·
          {{ device.environment.installations.join('、') || '默认目录未发现 CAD' }}</p>
        <p>{{ device.online ? '' : '上次检测 · ' }}{{ device.environment.running ? 'CAD 运行中' : '未检测到 CAD 进程' }}</p>
        <p v-if="device.environment.plugin_recent === null">需手动运行 DPDRAW</p>
        <p v-else>{{ device.environment.plugin_recent ? '插件心跳正常' : '未收到近期插件心跳' }}</p>
      </template>
      <button class="quiet" :disabled="busy" @click="revoke(device)"><Unlink />解绑</button>
    </article>
  </section>
</template>
