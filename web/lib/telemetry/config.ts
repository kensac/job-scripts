/**
 * Which telemetry this deployment asked for. Everything is off unless its
 * setting is present: an instance that configures nothing sends nothing.
 *
 * Browser analytics is compiled into the client bundle, so its settings
 * are build arguments of the image:
 * - NEXT_PUBLIC_POSTHOG_KEY turns on product analytics in the browser;
 *   NEXT_PUBLIC_POSTHOG_HOST is the browser's ingest host (a reverse proxy
 *   path such as /ingest is fine);
 * - NEXT_PUBLIC_RELEASE names the build, the same axis as the API's release.
 *
 * The server's are read when used, so a running container takes them from
 * its environment:
 * - POSTHOG_KEY (else the build's NEXT_PUBLIC_POSTHOG_KEY) turns on server
 *   error capture; POSTHOG_HOST is its ingest host;
 * - OTEL_EXPORTER_OTLP_ENDPOINT (or OTEL_EXPORTER_OTLP_TRACES_ENDPOINT)
 *   turns on server traces. The exporter reads the rest of the standard
 *   OTEL_* variables itself (headers, protocol).
 */
export const POSTHOG_KEY = process.env.NEXT_PUBLIC_POSTHOG_KEY || undefined
export const POSTHOG_BROWSER_HOST =
  process.env.NEXT_PUBLIC_POSTHOG_HOST || undefined
export const RELEASE = process.env.NEXT_PUBLIC_RELEASE || undefined

export function posthogServerKey(): string | undefined {
  return process.env.POSTHOG_KEY || POSTHOG_KEY
}

/** The server's ingest host. The browser's is used only when it is an
 *  absolute URL: a relative proxy path means nothing to a server. Absent,
 *  posthog-node uses its own default. */
export function posthogServerHost(): string | undefined {
  if (process.env.POSTHOG_HOST) return process.env.POSTHOG_HOST
  return POSTHOG_BROWSER_HOST && /^https?:\/\//.test(POSTHOG_BROWSER_HOST)
    ? POSTHOG_BROWSER_HOST
    : undefined
}

export function otelEnabled(): boolean {
  return Boolean(
    process.env.OTEL_EXPORTER_OTLP_ENDPOINT ||
    process.env.OTEL_EXPORTER_OTLP_TRACES_ENDPOINT,
  )
}
