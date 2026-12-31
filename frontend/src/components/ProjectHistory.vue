<script setup lang="ts">
import { ref } from 'vue'
import { ElIcon, ElPagination } from 'element-plus'
import { Clock, CircleCheck, RefreshLeft } from '@element-plus/icons-vue'
import { listProjectEvents } from '../api/projects'
import { useQuery } from '../composables/useQuery'
import { projectTime } from '../utils/project'

const props = defineProps<{ id: string }>()
const page = ref(1)
const { data, error, loading, reload } = useQuery(signal => listProjectEvents(props.id, page.value, signal))
</script>

<template>
  <section class="detail-section">
    <h2><ElIcon><Clock /></ElIcon>完成状态记录</h2>
    <p v-if="loading" role="status">正在读取记录…</p>
    <p v-else-if="error" role="alert">{{ error }} <button class="text-action" @click="reload">重试</button></p>
    <p v-else-if="!data?.total" class="quiet">暂无完成或重新打开的记录</p>
    <template v-else>
      <ol class="timeline">
        <li v-for="event in data.items" :key="event.id">
          <ElIcon :class="{ green: event.is_completed }">
            <CircleCheck v-if="event.is_completed" /><RefreshLeft v-else />
          </ElIcon>
          <div>
            <strong>{{ event.is_completed ? '标记完成' : '重新打开' }}</strong>
            <p>{{ event.created_by ?? '未记录操作人' }} · {{ projectTime(event.created_at) }}</p>
          </div>
        </li>
      </ol>
      <ElPagination v-if="data.total > data.page_size" v-model:current-page="page" :page-size="data.page_size"
        :total="data.total" size="small" layout="prev, pager, next" :pager-count="5" />
    </template>
  </section>
</template>
