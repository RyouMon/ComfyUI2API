import path from 'path'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react-swc'
import tailwindcss from '@tailwindcss/vite'

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: { alias: { '@': path.resolve(__dirname, './src') } },
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (!id.includes('node_modules')) return undefined
          if (id.includes('@assistant-ui')) return 'assistant-ui'
          if (id.includes('@radix-ui') || id.includes('cmdk')) return 'radix-ui'
          if (id.includes('lucide-react')) return 'lucide'
          if (id.includes('fflate') || id.includes('/yaml/')) return 'skill-tools'
          if (id.includes('/react/') || id.includes('/react-dom/') || id.includes('/scheduler/')) return 'react-vendor'
          return undefined
        },
      },
    },
  },
})
