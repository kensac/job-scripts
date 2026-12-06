'use client'

import { useCallback, useEffect, useState } from 'react'
import {
  Btn,
  ConfirmBtn,
  Input,
  Panel,
  PanelHead,
  Prose,
} from '@/app/admin/ui/kit'
import { fmtDateTime } from '@/app/admin/lib/format'
import type { AdminInvite } from '@/app/admin/lib/api'
import { BASE_PATH } from '@/lib/base-path'

/**
 * Invite by email: create a single-use sign-up link for one address, list
 * the outstanding ones, revoke with a two-step confirm. The API makes the
 * link itself, or through the identity provider the instance enrolls people
 * with when one is configured; either answers the same shapes. Inert while
 * the API reports invites as not configured.
 */
export function InvitesPanel() {
  const [invites, setInvites] = useState<AdminInvite[] | null>(null)
  const [configured, setConfigured] = useState(true)
  const [email, setEmail] = useState('')
  const [busy, setBusy] = useState(false)
  // Shown when the API cannot email the link itself.
  const [shareUrl, setShareUrl] = useState<string | null>(null)
  const [statusNote, setStatusNote] = useState<string | null>(null)
  // The pk currently being revoked, so a second click on the same row
  // cannot fire a second DELETE while the first is still outstanding.
  const [revoking, setRevoking] = useState<string | null>(null)

  const [loadFailed, setLoadFailed] = useState(false)
  const load = useCallback(() => {
    fetch(`${BASE_PATH}/admin/api/invites`, { cache: 'no-store' })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then((d: { rows: AdminInvite[]; configured: boolean }) => {
        setInvites(Array.isArray(d.rows) ? d.rows : [])
        setConfigured(Boolean(d.configured))
        setLoadFailed(false)
      })
      // NOT setInvites([]): a failed read rendered as "no pending
      // invites" with the form still live, so a duplicate invite could
      // be minted against a list that was never actually empty.
      .catch(() => setLoadFailed(true))
  }, [])

  useEffect(load, [load])

  // Which invites are out is unknown until the list is read, so no new
  // one is minted against a list that may already hold it.
  const unknown = loadFailed && invites === null
  const invite = useCallback(() => {
    // Enter in the field reaches here too, so a second press while the
    // first is in flight would mint a second invite.
    if (busy || unknown) return
    const addr = email.trim().toLowerCase()
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(addr)) return
    setBusy(true)
    setShareUrl(null)
    fetch(`${BASE_PATH}/admin/api/invites`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ email: addr }),
    })
      .then(async (r) => {
        const d = (await r.json()) as {
          emailed?: boolean
          invite_url?: string
          error?: { code?: string; message?: string }
        }
        if (!r.ok) {
          throw new Error(
            d.error?.code === 'INVITES_NOT_CONFIGURED'
              ? 'Invites are not configured yet.'
              : (d.error?.message ?? 'could not create the invite'),
          )
        }
        setEmail('')
        if (d.emailed) {
          // Sanctioned system email to the address the admin just typed.
          setStatusNote(`Invite emailed to ${addr}.`)
        } else if (d.invite_url) {
          setShareUrl(d.invite_url)
          setStatusNote('Email is not configured; share the link below.')
        }
        load()
      })
      .catch((e: Error) => setStatusNote(e.message))
      .finally(() => setBusy(false))
  }, [busy, unknown, email, load])

  const revoke = useCallback((pk: string) => {
    setRevoking(pk)
    fetch(`${BASE_PATH}/admin/api/invites/${encodeURIComponent(pk)}`, {
      method: 'DELETE',
    })
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(() => {
        setInvites((prev) => prev?.filter((i) => i.pk !== pk) ?? prev)
        setStatusNote('Invite revoked.')
      })
      .catch(() => setStatusNote('could not revoke the invite'))
      .finally(() => setRevoking(null))
  }, [])

  return (
    <Panel className="mt-4">
      <PanelHead title="Invite a user" />
      <Prose className="mt-1 text-xs">
        Sends a single-use sign-up link (valid 7 days) for that address; the
        invitee creates their account with it.
      </Prose>
      {!configured && invites !== null && (
        <Prose className="mt-2 text-xs text-[var(--x-ash)]">
          Invites are off: the API has no public address to put in a link. Set
          JOBTRACKER_PUBLIC_URL on the API to turn them on.
        </Prose>
      )}
      {loadFailed && invites === null && (
        <p className="mt-2 text-xs text-[var(--x-danger)]">
          Could not load the pending invites; what is already out there is
          unknown, so hold off on minting new ones.
        </p>
      )}
      <div className="mt-2 flex flex-wrap gap-2">
        <Input
          aria-label="Invitee email"
          type="email"
          className="w-72"
          placeholder="person@example.com"
          value={email}
          disabled={!configured || unknown}
          onChange={(e) => setEmail(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === 'Enter') invite()
          }}
        />
        <Btn
          variant="primary"
          disabled={busy || !configured || unknown || !email.trim()}
          onClick={invite}
        >
          {busy ? 'Inviting…' : 'Invite'}
        </Btn>
      </div>
      {statusNote && (
        <p className="mt-2 text-xs text-[var(--x-slate)]">{statusNote}</p>
      )}
      {shareUrl && (
        <Input
          aria-label="Invite link to share"
          readOnly
          className="mt-2 w-full font-mono text-xs"
          value={shareUrl}
          onFocus={(e) => e.currentTarget.select()}
        />
      )}
      {invites !== null && invites.length > 0 && (
        <ul className="mt-3 divide-y divide-[var(--x-hair)]">
          {invites.map((inv) => (
            <li key={inv.pk} className="flex items-center gap-3 py-2 text-sm">
              <span className="min-w-0 flex-1 truncate font-mono text-xs text-[var(--x-ink)]">
                {inv.email || '(no email)'}
              </span>
              <span className="text-xs whitespace-nowrap text-[var(--x-slate)] tabular-nums">
                {inv.expires ? `expires ${fmtDateTime(inv.expires)}` : ''}
              </span>
              <ConfirmBtn
                className="text-[var(--x-danger)]"
                confirm="Really revoke?"
                disabled={revoking === inv.pk}
                onConfirm={() => revoke(inv.pk)}
              >
                Revoke
              </ConfirmBtn>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}
