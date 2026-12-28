import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
const backend = 'http://127.0.0.1:8000';
export default defineConfig({
  plugins: [react()],
  server: { proxy: {
    '/api': backend, '/static': backend, '/shared': backend, '/public': backend, '/assets': backend,
    '/files': { target: backend, bypass(req) { if (!req.url?.includes('/download') && !req.url?.includes('/preview/content')) return '/index.html'; } },
  } },
  build: { outDir: 'dist', sourcemap: false },
});
