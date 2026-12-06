import path from 'node:path'
import createNextIntlPlugin from 'next-intl/plugin'

const repositoryRoot = path.join(import.meta.dirname, '..')

/**
 * WEB_BASE_PATH serves the app under a path ('/jobs') instead of the root
 * of its origin. Next compiles it into the routes and the client bundle,
 * so it is a build argument of the image, not a runtime setting.
 */
const basePath = (process.env.WEB_BASE_PATH ?? '').replace(/\/+$/, '')
if (basePath && !basePath.startsWith('/')) {
  throw new Error(`WEB_BASE_PATH must start with '/': ${basePath}`)
}

/** @type {import('next').NextConfig} */
const nextConfig = {
  basePath,
  env: { NEXT_PUBLIC_BASE_PATH: basePath },
  output: 'standalone',
  reactStrictMode: true,
  poweredByHeader: false,
  agentRules: false,
  // The workspace root is the repository's: the typed API client is
  // packages/api-client, beside this app, and its sources are compiled in.
  // Pinned rather than guessed from the lockfiles the repository holds.
  // The standalone server lands under .next/standalone/web/.
  turbopack: { root: repositoryRoot },
  outputFileTracingRoot: repositoryRoot,
  // @opentelemetry/instrumentation-http loads forwarded-parse through
  // createRequire(import.meta.url), which output file tracing cannot
  // follow; without this the standalone server lacks it once traces are on.
  outputFileTracingIncludes: {
    '/*': ['./node_modules/forwarded-parse/**'],
  },
}

const withNextIntl = createNextIntlPlugin('./i18n/request.ts')

export default withNextIntl(nextConfig)
