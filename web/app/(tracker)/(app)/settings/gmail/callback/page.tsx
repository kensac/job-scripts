'use client'

import { Suspense, useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { useRouter, useSearchParams } from 'next/navigation'
import { Panel, Spin, quietLink } from '@/app/admin/ui/kit'
import { gmailCallback } from '@/lib/jobs/tracker/client'
import { TrackerApiError } from '@/lib/jobs/tracker/types'

/**
 * Where Google sends the browser back. Reads ?code and ?state and posts
 * BOTH to the API unchanged (state is an authenticated token; any edit
 * invalidates it). The code exchange happens server-side so the client
 * secret never reaches this page. ?error=access_denied is the user
 * pressing Cancel on the consent screen: handled here, never posted.
 */
function CallbackInner() {
  const router = useRouter()
  const params = useSearchParams()
  const [state, setState] = useState<
    | { kind: 'working' }
    | { kind: 'done'; email: string | null }
    | { kind: 'cancelled' }
    | { kind: 'failed'; message: string }
  >({ kind: 'working' })
  const firedRef = useRef(false)

  useEffect(() => {
    if (firedRef.current) return
    firedRef.current = true
    if (params.get('error') === 'access_denied') {
      setState({ kind: 'cancelled' })
      return
    }
    const code = params.get('code')
    const oauthState = params.get('state')
    if (!code || !oauthState) {
      setState({
        kind: 'failed',
        message: 'Google sent the browser back without a sign-in code.',
      })
      return
    }
    gmailCallback(code, oauthState)
      .then((st) => {
        setState({ kind: 'done', email: st.account_email })
        setTimeout(() => router.replace('/preferences'), 1800)
      })
      .catch((e: unknown) => {
        const code = e instanceof TrackerApiError ? e.code : 'UNKNOWN'
        setState({
          kind: 'failed',
          message:
            code === 'INVALID_STATE'
              ? 'The sign-in took too long (the link is good for 10 minutes) or came back altered. Start again from Preferences.'
              : code === 'SCOPE_DECLINED'
                ? 'The Gmail read permission was unticked on the consent screen. Try again and leave it ticked; the tracker cannot read application emails without it.'
                : code === 'PROVIDER_ERROR'
                  ? 'Google had a problem completing the sign-in. Try again in a minute.'
                  : 'The sign-in could not be completed. Start again from Preferences.',
        })
      })
  }, [params, router])

  return (
    <div className="mx-auto max-w-xl py-10">
      <Panel>
        {state.kind === 'working' && (
          <p className="flex items-center gap-2 text-sm text-[var(--x-slate)]">
            <Spin /> Finishing the Google sign-in…
          </p>
        )}
        {state.kind === 'done' && (
          <p className="text-sm text-[var(--x-good)]">
            Connected {state.email ?? 'your mailbox'}. Taking you back to
            Preferences…
          </p>
        )}
        {state.kind === 'cancelled' && (
          <p className="text-sm text-[var(--x-slate)]">
            Sign-in cancelled; nothing was connected.
          </p>
        )}
        {state.kind === 'failed' && (
          <p className="text-sm text-[var(--x-slate)]">{state.message}</p>
        )}
        {state.kind !== 'working' && (
          <p className="mt-3 text-sm">
            <Link
              href="/preferences"
              className={`text-[var(--x-ink)] ${quietLink}`}
            >
              Back to Preferences
            </Link>
          </p>
        )}
      </Panel>
    </div>
  )
}

export default function GmailCallbackPage() {
  return (
    <Suspense fallback={null}>
      <CallbackInner />
    </Suspense>
  )
}
