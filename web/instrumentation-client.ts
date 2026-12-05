import posthog from 'posthog-js'
import { POSTHOG_BROWSER_HOST, POSTHOG_KEY } from '@/lib/telemetry/config'

/**
 * Run by Next before React hydrates. PostHog starts here only when this
 * deployment configured it; otherwise nothing is sent and posthog-js calls
 * elsewhere are no-ops on an uninitialised client.
 */
if (POSTHOG_KEY) {
  try {
    posthog.init(POSTHOG_KEY, {
      ...(POSTHOG_BROWSER_HOST ? { api_host: POSTHOG_BROWSER_HOST } : {}),
      defaults: '2026-01-30',
      person_profiles: 'identified_only',
      capture_pageview: true,
      capture_pageleave: true,
      autocapture: true,
      capture_exceptions: true,
    })
  } catch (e) {
    console.error('analytics failed to start', e)
  }
}
