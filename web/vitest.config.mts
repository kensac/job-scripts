import { defineConfig } from 'vitest/config'
import { resolve } from 'node:path'

export default defineConfig({
  test: {
    // Pure modules stay in Node; component tests opt into jsdom per file.
    environment: 'node',
    // Two kit tests parse every source file with the TypeScript compiler:
    // 2.3 s and 3.6 s alone on a laptop (2026-12-05), past the 5 s default
    // once every file runs in parallel beside a build.
    testTimeout: 30_000,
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
