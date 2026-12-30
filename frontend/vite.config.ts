import { fileURLToPath } from 'node:url'
import vue from '@vitejs/plugin-vue'
import { defineConfig, loadEnv } from 'vite'

const root = fileURLToPath(new URL('../', import.meta.url))

export default defineConfig(({ mode }) => {
  // 仅读取开发服务器所需的配置，不向客户端注入根目录 .env。
  const env = loadEnv(mode, root, ['APP_HOST', 'APP_PORT', 'WEB_PORT'])
  const host = env.APP_HOST === '0.0.0.0' ? '127.0.0.1' : env.APP_HOST || '127.0.0.1'
  return {
    plugins: [vue()],
    server: {
      port: Number(env.WEB_PORT || 5173),
      strictPort: true,
      proxy: {
        '/api': { target: `http://${host}:${env.APP_PORT || 8000}` },
      },
    },
  }
})
