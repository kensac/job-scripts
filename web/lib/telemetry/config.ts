/**
 * Which telemetry this deployment asked for. Everything is off unless its
 * setting is present: an instance that configures nothing sends nothing.
 *
 * - NEXT_PUBLIC_POSTHOG_KEY (and optionally NEXT_PUBLIC_POSTHOG_HOST, the
 *   browser's ingest host) turns on product analytics in the browser and
 *   error capture on the server. POSTHOG_HOST is the server's ingest host,
 *   for an instance whose browser host is a proxy the server need not use.
 * - OTEL_EXPORTER_OTLP_ENDPOINT (or OTEL_EXPORTER_OTLP_TRACES_ENDPOINT)
 *   turns on server traces. The exporter reads the rest of the standard
 *   OTEL_* variables itself (headers, protocol, sampling).
 */
export const POSTHOG_KEY = process.env.NEXT_PUBLIC_POSTHOG_KEY || undefined
export const POSTHOG_BROWSER_HOST =
  process.env.NEXT_PUBLIC_POSTHOG_HOST || undefined

/** The commit this build came from, the same axis as the API's release. */
export const RELEASE = process.env.NEXT_PUBLIC_RELEASE || undefined

export function posthogServerHost(): string | undefined {
  return process.env.POSTHOG_HOST || POSTHOG_BROWSER_HOST
}

export function otelEnabled(): boolean {
  return Boolean(
    process.env.OTEL_EXPORTER_OTLP_ENDPOINT ||
    process.env.OTEL_EXPORTER_OTLP_TRACES_ENDPOINT,
  )
}
