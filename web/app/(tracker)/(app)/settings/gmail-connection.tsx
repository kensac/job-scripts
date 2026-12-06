'use client'

import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { formatDate } from '@/lib/date'
import type { GmailStatus } from '@/lib/jobs/tracker/types'
import { Btn, ConfirmBtn, Notice, Skeleton, Tag } from '@/app/admin/ui/kit'
import {
  authorizeGmail,
  disconnectGmail,
  getGmailStatus,
} from '@/lib/jobs/tracker/client'
import { SettingRow } from '../../components/setting-row'

/**
 * The Gmail connection, as a settings row. Three states, not two: not
 * connected / connected / connected-but-expired. The third is a live
 * mailbox whose refresh token Google killed (expected in Testing mode,
 * ~7 days): mail ingest has stopped, so it must read as a prompt to act,
 * never as "connected" with an asterisk. Absent entirely when the feature
 * is not available to this account (the API says available:false, never
 * 403).
 */
export function GmailConnection() {
  const [status, setStatus] = useState<GmailStatus | null>(null)
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    // getGmailStatus never rejects; a failed read arrives flagged.
    getGmailStatus().then(setStatus)
  }, [])

  const connect = () => {
    setBusy(true)
    // Binary choice between the two REGISTERED redirect URIs; anything
    // else is refused server-side, so never derive it from the location.
    const redirect =
      window.location.origin === 'http://localhost:3000'
        ? 'http://localhost:3000/settings/gmail/callback'
        : undefined
    authorizeGmail(redirect)
      .then(({ authorization_url }) => {
        window.location.assign(authorization_url)
      })
      .catch(() => {
        toast.error('could not start the Google sign-in')
        setBusy(false)
      })
  }

  const description =
    'Connect the inbox you apply from and the tracker reads application mail (confirmations, rejections, interview invites) into your pipeline. Read-only; it never sends mail.'

  // A read that failed is not the same as an account without Gmail, and
  // must not silently remove the row.
  if (status?.read_failed) {
    return (
      <SettingRow
        title="Gmail"
        description="Could not load your Gmail connection; try a refresh."
      />
    )
  }

  // Skeleton, not shift: absent-then-appearing pushed the page around.
  if (status === null) {
    return (
      <SettingRow
        title="Gmail"
        description={description}
        control={<Skeleton className="h-8 w-32" />}
      />
    )
  }
  if (!status.available) return null

  if (!status.connected) {
    return (
      <SettingRow
        title="Gmail"
        description={description}
        control={
          <Btn variant="primary" disabled={busy} onClick={connect}>
            Connect Gmail
          </Btn>
        }
      />
    )
  }

  if (status.needs_reconnect) {
    return (
      <SettingRow
        title="Gmail"
        description={description}
        control={
          <Btn variant="primary" disabled={busy} onClick={connect}>
            Reconnect Gmail
          </Btn>
        }
      >
        <Notice tone="warn" className="mt-3">
          <span className="block">
            The connection to {status.account_email ?? 'your mailbox'} has
            expired and mail ingest has stopped. This happens roughly weekly
            while the app is in Google&apos;s testing mode; reconnecting resumes
            it.
          </span>
          {/* The provider's own reason, visible rather than hover-only:
              it is the one clue when the weekly-expiry story is wrong. */}
          {status.invalid_reason && (
            <span className="mt-1 block text-xs text-[var(--x-slate)]">
              Google&apos;s reason: {status.invalid_reason}
            </span>
          )}
        </Notice>
      </SettingRow>
    )
  }

  return (
    <SettingRow
      title="Gmail"
      description={
        <>
          <Tag tone="good">connected</Tag>{' '}
          <span className="text-[var(--x-ink)]">{status.account_email}</span>
          {status.connected_at && (
            <span className="tabular-nums">
              {' '}
              since {formatDate(status.connected_at)}
            </span>
          )}
        </>
      }
      control={
        <ConfirmBtn
          variant="outline"
          className="text-[var(--x-danger)]"
          confirm="Disconnect?"
          disabled={busy}
          onConfirm={() => {
            setBusy(true)
            disconnectGmail()
              .then(() => getGmailStatus().then(setStatus))
              .catch(() => toast.error('could not disconnect'))
              .finally(() => setBusy(false))
          }}
        >
          Disconnect
        </ConfirmBtn>
      }
    />
  )
}
