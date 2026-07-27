import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// The dev server proxies /api to the backend so the browser sees one origin.
// That keeps the session cookie first-party and means no CORS preflight on
// every request during development.
//
// The target is 127.0.0.1 rather than localhost on purpose. Node resolves
// `localhost` to ::1 before 127.0.0.1, and uvicorn's default bind is IPv4-only,
// so on any machine where something else holds ::1:8000 — WSL's relay and
// Docker Desktop both do on Windows — the proxy connects to that instead of the
// backend, gets an empty reply, and reports it to the browser as a bare 500
// with nothing in the backend log to explain it.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: process.env.VITE_API_TARGET || 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})
