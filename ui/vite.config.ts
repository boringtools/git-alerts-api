import { defineConfig } from 'vitest/config'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import path from 'path'

// https://vite.dev/config/
export default defineConfig({
  plugins: [tailwindcss(), react()],
  resolve: {
    alias: {
      '@': path.resolve(import.meta.dirname, './src'),
    },
  },
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.{ts,tsx}'],
    setupFiles: ['src/test/setup.ts'],
    restoreMocks: true,
    coverage: {
      provider: 'v8',
      // Logic only. Pages are covered by lint and the type check, not unit tests.
      include: ['src/lib/**', 'src/services/**', 'src/context/**', 'src/components/**'],
      exclude: ['src/**/*.test.{ts,tsx}'],
      // Measured 99 / 94 / 98 / 99 when the suite landed.
      thresholds: { lines: 95, statements: 95, functions: 90, branches: 85 },
    },
  },
})
