import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  return {
    plugins: [react()],
    build: {
      rolldownOptions: {
        input: { dashboard: 'index.html', classic: 'classic.html' },
      },
    },
    server: {
      proxy: {
        '/api': {
          // Server-only setting; keep the previous name for existing local setups.
          target: env.DEV_API_PROXY_TARGET || env.VITE_API_PROXY_TARGET || 'http://127.0.0.1:8000',
          changeOrigin: true,
        },
      },
    },
  }
})
