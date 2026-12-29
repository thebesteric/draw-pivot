<script setup lang="ts">
import { onUnmounted, ref, shallowRef } from 'vue'
import { ArrowRight, KeyRound, LogOut, RefreshCw } from '@lucide/vue'
import { createApi, errorMessage, type Api, type Dashboard } from './api'
import DevicePanel from './components/DevicePanel.vue'
import JobForm from './components/JobForm.vue'
import JobHistory from './components/JobHistory.vue'

const api = shallowRef<Api>()
const dashboard = shallowRef<Dashboard>({ devices: [], jobs: [] })
const key = ref('')
const authenticating = ref(false)
const error = ref('')
const synced = ref('')
let timer: number | undefined
let version = 0

function update(data: Dashboard) {
  dashboard.value = data
  synced.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  error.value = ''
}

async function login() {
  if (!key.value.trim() || authenticating.value) return
  authenticating.value = true
  const session = createApi(key.value.trim())
  key.value = ''
  try {
    update(await session.dashboard())
    api.value = session
    timer = window.setTimeout(refresh, 3000)
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    authenticating.value = false
  }
}

async function refresh() {
  if (!api.value) return
  window.clearTimeout(timer)
  const current = ++version
  try {
    const data = await api.value.dashboard()
    if (version === current) update(data)
  } catch (e) {
    if (version === current) error.value = errorMessage(e)
  } finally {
    if (version === current) timer = window.setTimeout(refresh, 3000)
  }
}

function logout() {
  version++
  window.clearTimeout(timer)
  api.value?.close()
  api.value = undefined
  dashboard.value = { devices: [], jobs: [] }
  error.value = ''
}
onUnmounted(logout)
</script>

<template>
  <main v-if="!api" class="login-shell">
    <section class="blueprint">
      <div class="brand"><i></i>Draw Pivot</div>
      <img src="./assets/plan.svg" alt="" />
      <div class="drawing-caption"><span>A–01 &nbsp; / &nbsp; 平面布置图</span><span>1 : 100</span></div>
    </section>
    <section class="login">
      <form id="auth" @submit.prevent="login">
        <div class="key-icon"><KeyRound :size="23" /></div>
        <h1>连接 CAD 工作区</h1>
        <p>输入启动后端服务时终端显示的工作区密钥。</p>
        <label for="key">工作区密钥</label>
        <input id="key" v-model="key" type="password" placeholder="粘贴工作区密钥" required autocomplete="off" />
        <p v-if="error" role="alert">{{ error }}</p>
        <button :disabled="authenticating || !key.trim()">
          {{ authenticating ? '正在连接…' : '进入工作区' }} <ArrowRight :size="18" />
        </button>
        <small>密钥仅在本页使用，刷新或退出后需重新输入。</small>
      </form>
    </section>
  </main>
  <template v-else>
    <header>
      <div class="container row">
        <div class="brand"><i></i>Draw Pivot</div>
        <button id="logout" class="quiet" @click="logout"><LogOut :size="16" />退出工作区</button>
      </div>
    </header>
    <main class="container dashboard">
      <div class="row">
        <h1>CAD 工作站</h1>
        <button class="quiet" @click="refresh"><RefreshCw :size="15" />{{ error ? '重新同步' : '已同步 ' + synced }}</button>
      </div>
      <p v-if="error" role="alert">{{ error }}</p>
      <div class="panels">
        <DevicePanel :devices="dashboard.devices" :api="api" @changed="refresh" />
        <JobForm :devices="dashboard.devices" :api="api" @submitted="refresh" />
      </div>
      <JobHistory :api="api" :jobs="dashboard.jobs" :devices="dashboard.devices" />
    </main>
  </template>
</template>
