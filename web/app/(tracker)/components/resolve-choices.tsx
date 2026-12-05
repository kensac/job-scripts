'use client'

import { Btn } from '@/app/admin/ui/kit'
import { fmtInt } from '@/app/admin/lib/format'
import type { ResolveChoice } from '@/lib/jobs/tracker/types'

// The choices array IS the interface: buttons render from it in server
// order, so a new decision type is a new choice value and no frontend
// change. Three parts of the ResolveChoice shape (lib/jobs/tracker/types)
// are load-bearing contract, not convenience:
//
// - `eligible: false` renders greyed WITH its reason as visible text. A
//   refused verb is shown refusing, never hidden, and the reason is never
//   a tooltip (no load-bearing info behind hover), so reasons must be
//   short printable clauses.
// - `affects.messages` is the blast radius stated BEFORE the action, in
//   the button itself: a verb that moves fourteen messages says so while
//   it is still a button (the assign modal's `messages_assigned` toast
//   arrived after the damage; this is that lesson moved up front).
// - An absent `affects` means exactly the named item and nothing else.
export type { ResolveChoice }

/**
 * The verb row for a resolution item.
 *
 * Deliberately dumb: no verb names are known here, no ordering is
 * imposed, and nothing distinguishes assign from adjudicate except what
 * the server sent. "Deliberately attached to nothing" and "looked and
 * found nothing" stay distinct because they arrive as distinct choices
 * with distinct labels, not because this component knows the difference.
 */
export function ResolveChoiceRow({
  choices,
  busy = false,
  size = 'md',
  onChoose,
}: {
  choices: ResolveChoice[]
  /** Disables every verb while one is in flight. */
  busy?: boolean
  /** `sm` inside a ledger row (the row-actions law, so no accent); `md`
   *  in the drawer and modal, where the recommended verb is primary. */
  size?: 'md' | 'sm'
  onChoose: (choice: ResolveChoice) => void
}) {
  return (
    <div className="flex flex-wrap items-start gap-1.5">
      {/* The server orders the choices with its recommendation first. In
          a view about one decision (the drawer, the modal) that first
          eligible verb wears the accent. In a ledger row it stays outline
          like the rest: the order still says which is recommended, and an
          accent on every row of fifty is a wall of primaries, not one. */}
      {choices.map((c, i) =>
        c.eligible ? (
          <Btn
            key={c.choice}
            variant={
              size === 'md' && choices.findIndex((x) => x.eligible) === i
                ? 'primary'
                : 'outline'
            }
            size={size}
            disabled={busy}
            onClick={() => onChoose(c)}
          >
            {c.label}
            {(c.affects?.messages ?? 1) > 1 && (
              <span className="text-[11px] text-[var(--x-ash)]">
                moves {fmtInt(c.affects!.messages)} messages
              </span>
            )}
          </Btn>
        ) : (
          <span
            key={c.choice}
            className={
              size === 'sm'
                ? 'inline-flex max-w-full flex-col rounded border border-[var(--x-hair)] px-2 py-0.5 text-xs text-[var(--x-ash)]'
                : 'inline-flex max-w-full flex-col rounded border border-[var(--x-hair)] px-2.5 py-1 text-sm text-[var(--x-ash)]'
            }
          >
            <span>{c.label}</span>
            {c.reason && <span className="text-[11px]">{c.reason}</span>}
          </span>
        ),
      )}
    </div>
  )
}
