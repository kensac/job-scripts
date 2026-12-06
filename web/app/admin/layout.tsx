import type { Metadata } from 'next'
import { Inter_Tight } from 'next/font/google'
import './ui/admin.css'

// The admin's own face: a tight variable grotesk, light headings via kit.
const interTight = Inter_Tight({
  subsets: ['latin'],
  weight: 'variable',
})
import { currentSession } from '@/lib/identity/session'
import {
  NotAnAdmin,
  SessionUnavailable,
  SignedOut,
} from '@/lib/identity/session-states'
import { PostHogIdentify } from '@/lib/posthog-identify'
import { AdminShell } from './ui/kit'
import { THEME_INIT_SCRIPT } from './ui/theme-init'

export const metadata: Metadata = {
  title: 'Job Tracker admin',
  description:
    'Set up and run this Job Tracker: sources, people, models, spend and workers',
  robots: { index: false, follow: false },
}

/**
 * Admin-only: this dashboard reads every user's audit log and its API routes
 * mutate budgets, signups, and the source catalog. Sign-in is not enough
 * (every tracker user holds a session), so access is the session's admin
 * flag as the API states it; the `app/admin/api/*` route handlers repeat
 * the check per request (lib/guard.ts) because a layout does not guard
 * route handlers, and the API enforces it on every admin route regardless.
 */
export default async function JobScriptsLayout({
  children,
}: {
  children: React.ReactNode
}) {
  const session = await currentSession()
  const denied =
    session.kind === 'unavailable' ? (
      <SessionUnavailable message={session.message} />
    ) : session.kind === 'signed-out' ? (
      <SignedOut />
    ) : !session.user.is_admin ? (
      <NotAnAdmin />
    ) : null
  if (denied || session.kind !== 'signed-in') {
    return (
      <div className={interTight.className}>
        <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
        {denied}
      </div>
    )
  }

  return (
    <div className={interTight.className}>
      <PostHogIdentify user={session.user} />
      <script dangerouslySetInnerHTML={{ __html: THEME_INIT_SCRIPT }} />
      <AdminShell>{children}</AdminShell>
    </div>
  )
}
