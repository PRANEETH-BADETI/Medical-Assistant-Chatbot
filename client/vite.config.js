import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), 'VITAAI_')
  const proxy = {
    '/api': {
      target: env.VITAAI_API_TARGET || 'http://127.0.0.1:8000',
      rewrite: path => path.replace(/^\/api/, ''),
    },
  }
  return { plugins: [react(), tailwindcss()], server: { proxy }, preview: { proxy } }
})
