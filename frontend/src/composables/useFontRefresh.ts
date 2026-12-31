import { onBeforeUnmount, onMounted, ref, watch, type Ref } from 'vue'
import { errorCode } from '../api'
import { fontChangeKey, fontRevision } from '../api/fonts'
import { previewDrawing } from '../api/workspace'
import type { Drawing } from '../types/cad'

/** 同页和跨标签变更及时复核，其他设备通过回到页面和定时检查同步。 */
export function useFontRefresh(
  projectId: string, fileId: string, systemOnly: Ref<boolean>, drawing: Ref<Drawing | undefined>, error: Ref<string>,
) {
  const status = ref('')
  let active: AbortController | undefined
  let timer: number | undefined
  let interval: number | undefined
  let pending = false
  let closed = false

  /** 多次启停合并为一次查询；预览解析期间收到新变更，在完成后再复核。 */
  function schedule() {
    if (closed) return
    window.clearTimeout(timer)
    timer = window.setTimeout(check, 250)
  }

  /** 不信任其他页面传入的数据，目录和底图均由服务端按当前会话重新鉴权。 */
  async function check() {
    const current = drawing.value
    if (closed || document.hidden || !current?.font_revision) return
    if (active) {
      pending = true
      return
    }
    const controller = new AbortController()
    active = controller
    const { signal } = controller
    const mode = systemOnly.value
    try {
      const version = await fontRevision(projectId, mode, signal)
      if (signal.aborted || drawing.value !== current) return
      status.value = ''
      if (version === current.font_revision) return
      status.value = '字体已变更，正在更新预览…'
      const fresh = await previewDrawing(projectId, fileId, signal, mode)
      if (signal.aborted || drawing.value !== current || systemOnly.value !== mode) return
      // 只替换同一原件的底图，房间编辑器继续持有未确认的校正数据。
      if (fresh.report.source_sha256 !== current.report.source_sha256) {
        status.value = '原件发生变化，请核对草稿后手动刷新。'
        return
      }
      drawing.value = fresh
      status.value = ''
    } catch (cause) {
      if (signal.aborted) return
      // 权限撤销必须移除已打开的图纸，网络波动则保留原视图并自动重试。
      if (['PROJECT_NOT_FOUND', 'FILE_NOT_FOUND'].includes(errorCode(cause) ?? '')) {
        drawing.value = undefined
        error.value = '项目或图纸已不可访问。'
      } else {
        status.value = '暂时无法同步字体，稍后自动重试。'
      }
    } finally {
      if (active === controller) active = undefined
      if (pending) {
        pending = false
        schedule()
      }
    }
  }

  /** 仅处理字体库的跨标签通知。 */
  function onStorage(event: StorageEvent) {
    if (event.key === fontChangeKey) schedule()
  }

  // 初次解析中也可能刚好发生变更，收到第一份结果后补查一次。
  watch(drawing, (next, previous) => {
    if (!next) {
      active?.abort()
      status.value = ''
    } else if (!previous) schedule()
  })
  onMounted(() => {
    window.addEventListener(fontChangeKey, schedule)
    window.addEventListener('storage', onStorage)
    window.addEventListener('focus', schedule)
    document.addEventListener('visibilitychange', schedule)
    interval = window.setInterval(schedule, 30000)
  })
  onBeforeUnmount(() => {
    closed = true
    window.clearTimeout(timer)
    window.clearInterval(interval)
    active?.abort()
    window.removeEventListener(fontChangeKey, schedule)
    window.removeEventListener('storage', onStorage)
    window.removeEventListener('focus', schedule)
    document.removeEventListener('visibilitychange', schedule)
  })
  return status
}
