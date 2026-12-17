import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// 开发时可用 SIM_API=http://127.0.0.1:8766 npm run dev 指向另一个后端；默认 8765（生产端口）
const API = process.env.SIM_API ?? 'http://127.0.0.1:8765'
const WS = API.replace(/^http/, 'ws')

export default defineConfig({
  plugins: [react()],
  base: './',
  build: { outDir: '../simcore/static', emptyOutDir: true, chunkSizeWarningLimit: 900 },
  server: {
    port: 5174,
    proxy: {
      '/api': API,
      '/ws': { target: WS, ws: true },
    },
  },
})
