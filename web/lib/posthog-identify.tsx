'use client'

import { useEffect } from 'react'
import posthog from 'posthog-js'
import { POSTHOG_KEY } from '@/lib/telemetry/config'

/**
 * Ties analytics events to the signed-in person, when analytics is
 * configured. Rendered by the gated layouts, which already hold the
 * session. The distinct id is the API's user id, the same key the API's
 * own events use.
 */
export function PostHogIdentify({
  user,
}: {
  user: { id: number; email: string; name: string | null } | null
}) {
  const id = user?.id
  const email = user?.email
  const name = user?.name
  useEffect(() => {
    if (!POSTHOG_KEY || id === undefined) return
    posthog.identify(String(id), {
      email: email ?? undefined,
      name: name ?? undefined,
    })
  }, [id, email, name])
  return null
}
