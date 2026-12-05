import type { Instrumentation } from 'next'

/** Server traces start here when this deployment configured an OTLP
 *  endpoint; see lib/telemetry/config.ts. */
export async function register(): Promise<void> {
  if (process.env.NEXT_RUNTIME !== 'nodejs') return
  const { otelEnabled } = await import('@/lib/telemetry/config')
  if (!otelEnabled()) return
  const { startOtel } = await import('@/lib/telemetry/otel')
  startOtel()
}

/** Every server-side error (route handlers, server components, server
 *  actions) passes through here; it is recorded when error capture is
 *  configured and costs nothing otherwise. */
export const onRequestError: Instrumentation.onRequestError = async (
  error,
  request,
  context,
) => {
  if (process.env.NEXT_RUNTIME !== 'nodejs') return
  const { captureServerException } = await import('@/lib/server-telemetry')
  await captureServerException(error, {
    boundary: 'server',
    path: request.path,
    method: request.method,
    routerKind: context.routerKind,
    routePath: context.routePath,
    routeType: context.routeType,
    digest:
      typeof error === 'object' && error !== null && 'digest' in error
        ? (error as { digest?: string }).digest
        : undefined,
  })
}
