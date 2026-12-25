import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          const normId = id.replace(/\\/g, '/')
          if (!normId.includes('node_modules')) return undefined
          if (
            normId.includes('/react/') ||
            normId.includes('/react-dom/') ||
            normId.includes('/react-router') ||
            normId.includes('/scheduler/')
          ) {
            return 'vendor-react'
          }
          if (
            normId.includes('/react-markdown/') ||
            normId.includes('/remark-') ||
            normId.includes('/rehype-') ||
            normId.includes('/unified/') ||
            normId.includes('/micromark') ||
            normId.includes('/mdast-') ||
            normId.includes('/hast-') ||
            normId.includes('/unist-') ||
            normId.includes('/vfile')
          ) {
            return 'vendor-markdown'
          }
          if (normId.includes('/lucide-react/')) {
            return 'vendor-icons'
          }
          if (normId.includes('/@tanstack/') || normId.includes('/zustand/')) {
            return 'vendor-state'
          }
          return undefined
        },
      },
    },
  },
  server: {
    port: 5174,
    strictPort: true,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
