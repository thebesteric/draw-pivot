<script setup lang="ts">
import { onBeforeUnmount, ref, watch } from 'vue'
import { errorMessage } from '../api'
import { roomApi, type DrawingGroup, type ReviewScope, type RoomShape, type VisionReview } from '../api/room'
import RoomExclusionTrial from './RoomExclusionTrial.vue'

const emit = defineEmits<{ inspect: [source: string] }>()

const props = defineProps<{
  projectId: string
  fileId: string
  scope: ReviewScope
  source: string
  group?: DrawingGroup
  draft?: RoomShape
  disabled: boolean
}>()
const categories = {
  coffee_table: '茶几', other_furniture: '其他家具', column: '柱', wall: '墙', shaft: '井道',
  room: '房间', other: '其他物件', unknown: '暂不能判断用途',
}
const messages = {
  ready: '', unknown: '证据不足，请对照原图判断。',
  disabled: '视觉复核已关闭，可继续人工核对。',
  unavailable: '模型暂不可用，可重试或人工核对。',
  crop_failed: '无法生成完整的局部线稿，请人工核对。',
  busy: '视觉复核繁忙，请稍后重试。',
}
const result = ref<VisionReview>()
const pending = ref(false)
const error = ref('')
let active: AbortController | undefined

/** 取消本组件的等待，不影响同一内环的其他复核者。 */
function reset() {
  active?.abort()
  active = undefined
  pending.value = false
  result.value = undefined
  error.value = ''
}
// 批量列表每次平移都会重新创建定位参数，按内容比较以免中断同一次请求。
watch(() => JSON.stringify([props.projectId, props.fileId, props.source, props.scope, props.group?.id, props.group?.version,
  props.disabled, props.draft]), reset)
onBeforeUnmount(reset)

/** 只有用户主动点击才会提交复核。结果仅在此处展示，不写入房间校正稿。 */
async function review() {
  if (pending.value || props.disabled) return
  const request = new AbortController()
  active = request
  pending.value = true
  error.value = ''
  try {
    const api = roomApi(props.projectId, props.fileId, request.signal)
    const value = await api.reviewVision(props.scope, props.source, props.group, !!result.value)
    if (active === request) result.value = value
  } catch (cause) {
    if (active === request) {
      result.value = undefined
      error.value = errorMessage(cause)
    }
  } finally {
    if (active === request) {
      active = undefined
      pending.value = false
    }
  }
}
</script>

<template>
  <div class="vision" :aria-busy="pending">
    <button type="button" :disabled="pending || disabled" @click="review">
      {{ pending ? '正在复核…' : result?.finding ? '刷新视觉建议' : result || error ? '重试视觉复核' : '视觉复核' }}
    </button>
    <span v-if="!result && !pending && !error">仅向模型发送匿名局部线稿</span>
    <div v-if="!pending" role="status">
      <template v-if="result?.finding">
        <strong>{{ result.status === 'unknown' ? '' : '可能是' }}{{ categories[result.finding.category] }}</strong>
        <span v-if="result.cache === 'hit'"> · 已缓存</span>
        <p>{{ result.finding.evidence }}</p>
        <p v-if="result.finding.uncertainty">仍需核对 {{ result.finding.uncertainty }}</p>
        <RoomExclusionTrial v-if="result.trial" :trial="result.trial" :source="source" />
        <button v-if="result.trial?.status === 'candidate'" type="button" :disabled="disabled" @click="emit('inspect', source)">
          {{ draft ? '高亮并核对试算图元' : '进入单间核对' }}
        </button>
        <p>仅供参考，未更改边界或排除图元。</p>
      </template>
      {{ error || (result && messages[result.status]) }}
    </div>
  </div>
</template>

<style scoped>
.vision { grid-column: 1 / -1; margin: 5px 0; font-size: 12px; line-height: 1.6; overflow-wrap: anywhere; }
.vision button { background: var(--tint); color: var(--accent); cursor: pointer; padding: 5px 8px; border-radius: 5px; margin-right: 6px; }
.vision button:disabled { opacity: .6; cursor: default; }
.vision span, .vision p { color: var(--muted); margin: 3px 0; }
.vision strong { display: inline-block; margin-top: 5px; }
</style>
