import { ref, shallowRef, watchEffect } from 'vue'
import { errorMessage } from '../api'

/** 跟踪查询条件，条件变化或页面卸载时丢弃旧请求，避免项目之间串数据。 */
export function useQuery<T>(fetchData: (signal: AbortSignal) => Promise<T>) {
  const data = shallowRef<T>()
  const loading = ref(false)
  const error = ref('')
  const revision = ref(0)

  /** 在用户重试或项目写入成功后重新读取服务端状态。 */
  function reload() {
    revision.value++
  }

  watchEffect(async (onCleanup) => {
    // 订阅主动刷新信号，其他查询依赖由 fetchData 在首次 await 之前读取。
    void revision.value
    const controller = new AbortController()
    const { signal } = controller
    onCleanup(() => controller.abort())
    loading.value = true
    error.value = ''
    data.value = undefined
    try {
      const value = await fetchData(signal)
      if (!signal.aborted) data.value = value
    } catch (cause) {
      if (!signal.aborted) error.value = errorMessage(cause)
    } finally {
      if (!signal.aborted) loading.value = false
    }
  })

  return { data, loading, error, reload }
}
