import { defineConfig } from 'vite'

export default defineConfig({
  base: './',
  server: { host: '127.0.0.1', fs: { strict: true, allow: ['.'] } },
  build: { sourcemap: false },
})
