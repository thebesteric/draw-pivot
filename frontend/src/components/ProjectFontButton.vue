<script setup lang="ts">
import { defineAsyncComponent, ref } from 'vue'
import { ElButton, ElDialog } from 'element-plus'

const FontLibrary = defineAsyncComponent(() => import('./FontLibrary.vue'))
defineProps<{ projectId: string; writable: boolean }>()
const open = ref(false)
</script>

<template>
  <ElButton link type="primary" class="project-font-button" @click="open = true">项目字体库</ElButton>
  <ElDialog v-model="open" title="项目字体库" width="min(860px, 94vw)" top="7vh" append-to-body destroy-on-close>
    <div class="project-font-body">
      <FontLibrary v-if="open" :key="projectId" :project-id="projectId" :writable="writable" />
    </div>
  </ElDialog>
</template>

<style scoped>
.project-font-button { font-size: 13px; }
.project-font-body { max-height: 74vh; overflow: auto; }
.project-font-body :deep(.font-library) { padding: 4px 2px 2px; }
</style>
