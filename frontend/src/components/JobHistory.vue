<script setup lang="ts">
import { computed, ref } from 'vue'
import { Download, History } from '@lucide/vue'
import { errorMessage, states, type Api, type Device, type Job } from '../api'

const props = defineProps<{ devices: Device[]; jobs: Job[]; api: Api }>()
const names = computed(() => new Map(props.devices.map(d => [d.id, d.name])))
const error = ref('')
const downloading = ref('')

async function download(id: string) {
  error.value = ''
  downloading.value = id
  try {
    await props.api.download(id)
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    downloading.value = ''
  }
}
</script>

<template>
  <section class="card">
    <div class="row"><h2><History />绘图记录</h2><small>最近 100 项</small></div>
    <p v-if="error" role="alert">{{ error }}</p>
    <p v-if="!jobs.length" class="no-jobs">提交绘图任务后，可以在这里查看进度、下载 DWG。</p>
    <article v-for="job in jobs" :key="job.id" class="row">
      <div>
        <b>{{ job.name }}</b>
        <p>{{ names.get(job.device) || '已解绑设备' }} · {{ new Date(job.created * 1000).toLocaleString('zh-CN') }} · {{ job.id.slice(0, 8) }}</p>
        <p v-if="job.detail">{{ job.detail }}</p>
      </div>
      <div class="row">
        <span class="tag" :class="{good: job.state === 'completed', bad: job.state === 'failed'}">{{ states[job.state] }}</span>
        <button v-if="job.state === 'completed'" class="secondary" :disabled="!!downloading" @click="download(job.id)">
          <Download />{{ downloading === job.id ? '下载中…' : '下载 DWG' }}
        </button>
      </div>
    </article>
  </section>
</template>
