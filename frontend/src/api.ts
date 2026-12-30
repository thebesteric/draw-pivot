import axios from 'axios'

export const api = axios.create({ baseURL: '/api/v1', timeout: 10000 })

export function errorMessage(error: unknown): string {
  const message = axios.isAxiosError(error) && error.response?.data?.message
  return typeof message === 'string' ? message : '无法连接服务，请稍后重试'
}
