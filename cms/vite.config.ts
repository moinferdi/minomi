import { fileURLToPath, URL } from 'node:url'

import tailwindcss from '@tailwindcss/vite'
import vue from '@vitejs/plugin-vue'
import { defineConfig, loadEnv } from 'vite'

// Vite configuration of the CMS frontend.
//
// In development the API is reached through a proxy (/api -> backend), so
// there are no CORS issues and the code always uses relative paths – identical
// to the production setup (nginx proxy in the container).
export default defineConfig(({ mode }) => {
  // Load .env / .env.development (also variables without the VITE_ prefix)
  const env = loadEnv(mode, process.cwd(), '')
  const proxyTarget = env.API_PROXY_TARGET || 'http://localhost:8000'

  return {
    plugins: [vue(), tailwindcss()],
    resolve: {
      alias: {
        '@': fileURLToPath(new URL('./src', import.meta.url)),
      },
    },
    server: {
      port: 5173,
      proxy: {
        '/api': {
          target: proxyTarget,
          changeOrigin: true,
        },
        '/media': {
          target: proxyTarget,
          changeOrigin: true,
        },
      },
    },
    test: {
      environment: 'happy-dom',
      globals: true,
      setupFiles: ['./src/test/setup.ts'],
      include: ['src/**/*.spec.ts'],
      coverage: {
        provider: 'v8',
        reporter: ['text', 'html', 'json-summary'],
        include: ['src/**/*.{ts,vue}'],
        exclude: [
          'src/main.ts',
          'src/vite-env.d.ts',
          'src/components/ui/**',
          'src/test/**',
          'src/**/*.d.ts',
        ],
        thresholds: {
          statements: 95,
          branches: 90,
          functions: 95,
          lines: 95,
        },
      },
    },
  }
})
