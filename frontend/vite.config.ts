import path from 'path';
import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';
import tailwindcss from '@tailwindcss/vite';

export default defineConfig({
  server: {
    // 개발 환경: Vite dev server (HMR 지원)
    port: 3000,
    host: '0.0.0.0',
    // changeOrigin이 Host를 바꾸므로, 서버가 개발 서버를 거친 요청인지 알 수 있게 원래 주소를 X-Forwarded-*로 넘긴다.
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        xfwd: true,
      },
      '/health': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
        xfwd: true,
      },
    },
  },
  build: {
    // 배포 환경: FastAPI가 서빙하는 경로로 직접 빌드 출력
    outDir: '../backend/app/static',
    emptyOutDir: true,
  },
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: {
      '@': path.resolve(__dirname, 'src'),
    },
  },
});
