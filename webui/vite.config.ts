import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import { fileURLToPath } from 'node:url'

// Dev: `npm run dev` proxies to a running `ozek-server` (default :8787).
const target = process.env.OZEK_URL || 'http://127.0.0.1:8787'

export default defineConfig({
  base: '/ui/',
  plugins: [vue()],
  build: {
    outDir: fileURLToPath(new URL('../ozek/webui_dist', import.meta.url)),
    emptyOutDir: true,
    chunkSizeWarningLimit: 800,
  },
  server: {
    proxy: {
      // The admin API is same-origin only: present the proxied request as
      // coming from the server's own origin.
      '/api': {
        target,
        changeOrigin: true,
        configure: (proxy) => {
          proxy.on('proxyReq', (req) => req.setHeader('origin', target))
        },
      },
      '/v1': { target, changeOrigin: true },
      '/health': { target, changeOrigin: true },
    },
  },
})
