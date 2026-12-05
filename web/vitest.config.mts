import { defineConfig } from 'vitest/config'
import { resolve } from 'node:path'

export default defineConfig({
  test: {
    // Pure modules stay in Node; component tests opt into jsdom per file.
    environment: 'node',
    setupFiles: ['./vitest.setup.ts'],
    include: ['**/*.test.{ts,tsx}', 'scripts/**/*.test.mjs'],
    exclude: ['node_modules/**', '.next/**'],
  },
  resolve: {
    alias: {
      '@': resolve(import.meta.dirname, '.'),
      'server-only': resolve(import.meta.dirname, 'tests/server-only.ts'),
    },
  },
})
