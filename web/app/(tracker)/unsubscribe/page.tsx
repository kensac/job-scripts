import Link from 'next/link'
import { redirect } from 'next/navigation'
import { apiBase } from '@/lib/identity/upstream'

export const dynamic = 'force-dynamic'

/**
 * Unsubscribe target for the daily digest email. Deliberately outside
 * the (app) group and ungated: the link must work from a logged-out
 * browser, identified purely by the emailed token.
 *
 * The GET renders a confirm button and WRITES NOTHING: mail clients and
 * link scanners prefetch emailed GETs, and when this page unsubscribed
 * while rendering, people were unsubscribed without clicking. The write
 * happens in the confirm button's server action (a POST), and RFC 8058
 * one-click clients POST straight to this URL, which proxy.ts rewrites to
 * the API's own unsubscribe route. The emailed token is the only
 * credential either path carries.
 */

const quiet =
  'text-[var(--x-ink)] underline decoration-dotted decoration-[var(--x-smoke)] underline-offset-4 hover:decoration-[var(--x-slate)]'

async function unsubscribe(formData: FormData) {
  'use server'
  const token = String(formData.get('token') ?? '')
  const base = apiBase()
  let state: 'done' | 'unknown' | 'error' = 'error'
  if (token && base) {
    try {
      const res = await fetch(
        `${base}/v1/digest/unsubscribe?token=${encodeURIComponent(token)}`,
        { method: 'POST', cache: 'no-store' },
      )
      state = res.ok ? 'done' : res.status === 404 ? 'unknown' : 'error'
    } catch {
      state = 'error'
    }
  } else if (!token) {
    state = 'unknown'
  }
  redirect(`/unsubscribe?token=${encodeURIComponent(token)}&state=${state}`)
}

function PrefsLink() {
  return (
    <Link href="/preferences" className={quiet}>
      Preferences
    </Link>
  )
}

export default async function UnsubscribePage({
  searchParams,
}: {
  searchParams: Promise<{ token?: string; state?: string }>
}) {
  const { token, state: stateParam } = await searchParams
  const state: 'confirm' | 'done' | 'unknown' | 'error' = !token
    ? 'unknown'
    : stateParam === 'done'
      ? 'done'
      : stateParam === 'unknown'
        ? 'unknown'
        : stateParam === 'error'
          ? 'error'
          : 'confirm'

  return (
    <div className="rampx flex min-h-screen items-center justify-center bg-[var(--x-canvas)] p-8">
      <div className="w-full max-w-md rounded-lg border border-[var(--x-hair)] bg-[var(--x-card)] p-6 text-center">
        {state === 'confirm' && (
          <>
            <h1 className="text-[22px] leading-tight font-light tracking-[-0.02em] text-[var(--x-ink)]">
              Stop the daily job emails?
            </h1>
            <p className="mt-2 text-sm text-[var(--x-slate)]">
              This turns off the digest for the account this link was sent to.
              Nothing else about the account changes.
            </p>
            <form action={unsubscribe} className="mt-4">
              <input type="hidden" name="token" value={token} />
              <button
                type="submit"
                className="rounded border border-[var(--x-hair)] bg-[var(--x-ink)] px-4 py-1.5 text-sm text-[var(--x-canvas)] hover:opacity-90"
              >
                Unsubscribe
              </button>
            </form>
          </>
        )}
        {state === 'done' && (
          <>
            <h1 className="text-[22px] leading-tight font-light tracking-[-0.02em] text-[var(--x-ink)]">
              You are unsubscribed
            </h1>
            <p className="mt-2 text-sm text-[var(--x-slate)]">
              No more daily job emails. Changed your mind? Turn the digest back
              on under <PrefsLink /> any time.
            </p>
          </>
        )}
        {state === 'unknown' && (
          <>
            <h1 className="text-[22px] leading-tight font-light tracking-[-0.02em] text-[var(--x-ink)]">
              That link did not work
            </h1>
            <p className="mt-2 text-sm text-[var(--x-slate)]">
              The unsubscribe link looks expired or incomplete. You can also
              turn the digest off under <PrefsLink />.
            </p>
          </>
        )}
        {state === 'error' && (
          <>
            <h1 className="text-[22px] leading-tight font-light tracking-[-0.02em] text-[var(--x-ink)]">
              Something went wrong
            </h1>
            <p className="mt-2 text-sm text-[var(--x-slate)]">
              Could not reach the tracker just now; try again in a minute, or
              turn the digest off under <PrefsLink />.
            </p>
          </>
        )}
      </div>
    </div>
  )
}
