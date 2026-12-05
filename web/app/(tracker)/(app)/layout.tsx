import { currentSession } from '@/lib/identity/session'
import { SessionUnavailable, SignedOut } from '@/lib/identity/session-states'
import { PostHogIdentify } from '@/lib/posthog-identify'
import { TrackerShell } from '../components/shell'

/**
 * Every tracker screen belongs to the signed-in person. The session is the
 * API's answer for this request's cookie; what the person may read or
 * spend is decided by the API on each call, not here.
 */
export default async function JobTrackerLayout({
  children,
}: {
  children: React.ReactNode
}) {
  const session = await currentSession()
  if (session.kind === 'unavailable') {
    return <SessionUnavailable message={session.message} />
  }
  if (session.kind === 'signed-out') return <SignedOut />

  // The API's admin flag, so the tracker pages can say the limit the API
  // will actually apply.
  return (
    <>
      <PostHogIdentify user={session.user} />
      <TrackerShell isAdmin={session.user.is_admin}>{children}</TrackerShell>
    </>
  )
}
