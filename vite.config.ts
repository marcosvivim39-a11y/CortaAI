import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

const proxy = {
  '/cortaai-api': {
    target: 'http://127.0.0.1:8000',
    changeOrigin: true,
    rewrite: (path: string) => path.replace(/^\/cortaai-api/, ''),
  },
  '/cortaai-radar': {
    target: 'http://127.0.0.1:8001',
    changeOrigin: true,
    rewrite: (path: string) => path.replace(/^\/cortaai-radar/, ''),
  },
}

export default defineConfig({
  plugins: [react()],

  server: {
    host: '0.0.0.0',
    port: 5173,
    allowedHosts: true,
    proxy,
  },

  preview: {
    host: '0.0.0.0',
    allowedHosts: true,
    proxy,
  },
})
