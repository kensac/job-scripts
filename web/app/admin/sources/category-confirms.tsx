import { Btn, Notice } from '@/app/admin/ui/kit'
import { fmtInt } from '@/app/admin/lib/format'
import type { PendingSwitchOff } from './source-ops'

/**
 * The category counterpart of the drawer's single-source confirm: same
 * tone, same two verbs, and the consequence stated in the users' terms
 * before anything is written.
 */
export function CategoryOffConfirm({
  pending,
  busy,
  onConfirm,
  onCancel,
}: {
  pending: PendingSwitchOff
  busy: boolean
  onConfirm: () => void
  onCancel: () => void
}) {
  return (
    <Notice
      tone="danger"
      actions={
        <>
          <Btn
            variant="outline"
            size="sm"
            className="text-[var(--x-danger)]"
            disabled={busy}
            onClick={onConfirm}
          >
            Turn off anyway
          </Btn>
          <Btn variant="ghost" size="sm" onClick={onCancel}>
            Keep on
          </Btn>
        </>
      }
    >
      {pending.subscriptions > 0 ? (
        <>
          Active {pending.label} sources carry{' '}
          <span className="tabular-nums">{fmtInt(pending.subscriptions)}</span>{' '}
          subscription{pending.subscriptions === 1 ? '' : 's'}. Turning them off
          stops new postings for those users.
        </>
      ) : (
        <>
          This turns off every active {pending.label} source: the scrape and any
          AI spend stop for the whole set.
        </>
      )}
    </Notice>
  )
}

/** The staged cadence choice, confirmed before it re-schedules a set. */
export function CadenceConfirm({
  pending,
  busy,
  onConfirm,
  onCancel,
}: {
  pending: { hours: number; label: string; count: number }
  busy: boolean
  onConfirm: () => void
  onCancel: () => void
}) {
  return (
    <Notice
      tone="quiet"
      className="mt-2 text-[var(--x-ink)]"
      actions={
        <>
          <Btn variant="primary" size="sm" disabled={busy} onClick={onConfirm}>
            Re-schedule
          </Btn>
          <Btn variant="ghost" size="sm" onClick={onCancel}>
            Cancel
          </Btn>
        </>
      }
    >
      Pull every <span className="tabular-nums">{fmtInt(pending.hours)}</span>h
      for <span className="tabular-nums">{fmtInt(pending.count)}</span> active{' '}
      {pending.label} board{pending.count === 1 ? '' : 's'}?
    </Notice>
  )
}
