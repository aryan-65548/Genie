import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const api = process.env.API_URL || 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [react()],
  // Same origin as the API in development, as in production, so the sign-in cookie just works.
  server: { proxy: { '/api': api, '/auth': api } },
})
