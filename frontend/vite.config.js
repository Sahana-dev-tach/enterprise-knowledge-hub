import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'

// During development the Vite server forwards /api requests to FastAPI,
// so the browser sees one address and cookies work without CORS.
// Set VITE_API_TARGET to change the backend address.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')

  return {
    plugins: [react()],
    server: {
      port: 5173,
      proxy: {
        '/api': {
          target: env.VITE_API_TARGET || 'http://127.0.0.1:8001',
          changeOrigin: false
        }
      }
    }
  }
})
