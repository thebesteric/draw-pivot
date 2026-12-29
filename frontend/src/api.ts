export interface Device {
  id: string
  name: string
  online: boolean
  environment: {
    system: 'Windows' | 'macOS'
    engine: 'C#' | 'AutoLISP'
    installations: string[]
    running: boolean
    plugin_recent: boolean | null
  } | null
}

export const states = {
  queued: '排队中', preparing: '准备副本', waiting_cad: '等待 CAD', drawing: '绘制中',
  review: '等待设计师确认', uploading: '回传中', failed: '未完成', completed: '已完成',
}

export interface Job {
  id: string
  device: string
  name: string
  state: keyof typeof states
  detail: string
  created: number
}

export interface Dashboard {
  jobs: Job[]
  devices: Device[]
}

export function createApi(key: string) {
  const controller = new AbortController()

  async function request(path: string, options: RequestInit = {}) {
    const response = await fetch('/api/' + path, {
      ...options,
      signal: controller.signal,
      cache: 'no-store',
      headers: { Authorization: 'Bearer ' + key },
    })
    if (!response.ok) {
      const data = await response.json().catch(() => ({}))
      throw new Error(typeof data.detail === 'string' ? data.detail : '请求失败，请检查文件和工作区连接。')
    }
    return response
  }

  return {
    close: () => controller.abort(),
    async dashboard(): Promise<Dashboard> {
      return (await request('dashboard')).json()
    },
    async pair(): Promise<string> {
      const { code } = await (await request('codes', { method: 'POST' })).json()
      return code
    },
    async revoke(id: string) {
      await request('devices/' + id, { method: 'DELETE' })
    },
    async submit(target: string, source: File, plan: File) {
      const body = new FormData()
      body.append('target', target)
      body.append('source', source)
      body.append('plan', await plan.text())
      await request('jobs', { method: 'POST', body })
    },
    async download(id: string) {
      const response = await request('jobs/' + id + '/result')
      const link = document.createElement('a')
      link.href = URL.createObjectURL(await response.blob())
      link.download = 'draft-' + id.slice(0, 8) + '.dwg'
      link.click()
      window.setTimeout(() => URL.revokeObjectURL(link.href), 60000)
    },
  }
}

export type Api = ReturnType<typeof createApi>

export function errorMessage(error: unknown): string {
  if (error instanceof TypeError) return '无法连接工作区，请检查后端服务。'
  return error instanceof Error ? error.message : '操作失败，请重试。'
}
