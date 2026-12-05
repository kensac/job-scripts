'use client'

import { useEffect } from 'react'
import posthog from 'posthog-js'
import { Btn, LoadState } from '@/app/admin/ui/kit'

/** Tracker boundary: sits inside the rail shell, so the crashed page is
 *  replaced while navigation keeps working. */
export default function TrackerError({
  error,
  reset,
}: {
  error: Error & { digest?: string }
  reset: () => void
}) {
  useEffect(() => {
    posthog.captureException(error, {
      boundary: 'job-tracker',
      digest: error.digest,
    })
  }, [error])

  return (
    <div className="flex flex-col items-start gap-3 py-8">
      <LoadState state="error" noun="this page" />
      <p className="text-xs text-[var(--x-slate)]">
        The crash has been reported. The rest of the tracker still works from
        the rail; trying again usually recovers this page.
      </p>
      <Btn variant="outline" onClick={reset}>
        Try again
      </Btn>
    </div>
  )
}
