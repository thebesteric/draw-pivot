<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { loadAvatarUrl } from '../api/avatars'
import { avatarInitial } from '../utils/user'

const props = withDefaults(defineProps<{
  userId?: string
  avatarKey?: string | null
  name?: string | null
  username?: string | null
  previewUrl?: string | null
  size?: number
}>(), {
  userId: undefined,
  avatarKey: null,
  name: null,
  username: null,
  previewUrl: null,
  size: 34,
})

const resolvedUrl = ref<string | null>(null)
let ticket = 0

/** 优先展示本地待上传预览，其次按头像标识读取带鉴权缓存的图片。 */
watch(
  () => [props.previewUrl, props.userId, props.avatarKey] as const,
  async ([preview, userId, avatarKey]) => {
    const current = ++ticket
    if (preview) {
      resolvedUrl.value = preview
      return
    }
    if (!userId || !avatarKey) {
      resolvedUrl.value = null
      return
    }
    const url = await loadAvatarUrl(userId, avatarKey)
    if (current === ticket) {
      resolvedUrl.value = url
    }
  },
  { immediate: true },
)

const initial = computed(() => avatarInitial(props.name, props.username))
const boxStyle = computed(() => ({
  width: `${props.size}px`,
  height: `${props.size}px`,
  fontSize: `${Math.max(13, Math.round(props.size * 0.45))}px`,
}))
</script>

<template>
  <span class="user-avatar" :style="boxStyle" aria-hidden="true">
    <img v-if="resolvedUrl" :src="resolvedUrl" alt="" />
    <span v-else>{{ initial }}</span>
  </span>
</template>

<style scoped>
.user-avatar {
  display: inline-grid;
  place-items: center;
  border-radius: 50%;
  overflow: hidden;
  background: var(--tint);
  color: var(--accent);
  font-family: var(--serif);
  font-weight: 600;
  border: 1px solid #e6d5c8;
  flex: none;
  user-select: none;
}
.user-avatar img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  display: block;
}
</style>
