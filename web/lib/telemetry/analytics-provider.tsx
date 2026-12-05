'use client'

import posthog from 'posthog-js'
import { PostHogProvider } from 'posthog-js/react'
import { POSTHOG_KEY } from './config'

/** Hands the PostHog client to the tree when analytics is configured.
 *  Initialisation is in instrumentation-client.ts, before hydration, so an
 *  identify from a layout's effect never meets an uninitialised client. */
export function AnalyticsProvider({ children }: { children: React.ReactNode }) {
  if (!POSTHOG_KEY) return <>{children}</>
  return <PostHogProvider client={posthog}>{children}</PostHogProvider>
}
