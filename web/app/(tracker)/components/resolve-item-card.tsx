'use client'

import { useState } from 'react'
import {
  Btn,
  EmptyText,
  Hint,
  RowChevron,
  Signal,
  SubLine,
  Tag,
  Td,
  Tr,
} from '@/app/admin/ui/kit'
import { fmtDateTime, humanize } from '@/app/admin/lib/format'
import { ResolveChoiceRow } from './resolve-choices'
import type { ResolveChoice, ResolveItem } from '@/lib/jobs/tracker/types'

type TargetOption = NonNullable<ResolveItem['candidates']>[number]

/**
 * The list a verb draws its target from, read off the payload by the name
 * the server gave in `target_source`.
 *
 * Generic on purpose. `target_source` is not a constant: the queue row
 * names `candidates`, while the separate message-candidates picker names
 * `applications` and carries no `candidates` key at all. A lookup table
 * mapping the one value this surface happens to see would be the same
 * hardcoding the field exists to remove, moved one module along - so this
 * indexes the payload rather than knowing any key.
 *
 * No verb NAME appears anywhere in this file either: a verb that takes an
 * argument announces it with `needs_target`.
 */
function targetOptions(item: ResolveItem, source?: string): TargetOption[] {
  if (!source) return []
  const list = (item as unknown as Record<string, unknown>)[source]
  return Array.isArray(list) ? (list as TargetOption[]) : []
}

/** The heading, chosen by what the item actually carries. */
function itemTitle(item: ResolveItem): string {
  if (item.message?.subject) return item.message.subject
  if (item.application) {
    const { company_name, title } = item.application
    if (company_name && title) return `${company_name} · ${title}`
    if (company_name) return company_name
    if (title) return title
  }
  if (item.message) return '(no subject)'
  return humanize(item.kind)
}

/**
 * What answering reaches beyond the row, said BEFORE the button is
 * pressed. When the board will not move, this says so: most applications
 * have no board row, and an interface that promises a move it cannot make
 * is the exact bug the endpoint was fixed for.
 *
 * Shared with the context drawer's header, which renders the same
 * sentence: the claim about what a click does must not vary with which
 * surface the click comes from.
 */
export function ImpliesSignal({
  implies,
}: {
  implies: NonNullable<ResolveItem['implies']>
}) {
  return (
    <Signal>
      {implies.board_updated
        ? implies.from_status
          ? `Answering moves this from ${humanize(implies.from_status)} to ${humanize(implies.board_status)} on your board.`
          : `Answering sets this to ${humanize(implies.board_status)} on your board.`
        : // `reason` is written to stand alone, so it is used alone.
          // Appending it to a sentence that already made the point
          // produced two clauses fighting each other, the second
          // starting lowercase after a full stop.
          (implies.reason ??
          'Answering records the decision but moves nothing on your board.')}
    </Signal>
  )
}

/**
 * The same claim in the ledger's register: one clause under the verbs.
 * The drawer carries the full sentence; a row that repeated it fifty
 * times down the page was most of what made the old queue a wall.
 */
function impliesClause(implies: NonNullable<ResolveItem['implies']>): string {
  return implies.board_updated
    ? `moves your board to ${humanize(implies.board_status)}`
    : 'moves nothing on your board'
}

/**
 * The verbs plus the target picker, as one unit.
 *
 * Shared between the ledger row and the context drawer's footer so a
 * decision made from either travels the same path: same choices array,
 * same needs_target handling, same resolve endpoint. The picker is
 * deliberately NOT the assign modal: that writes through `assignMessage`,
 * which does not pass through the resolve log, and an inbox whose
 * decisions the decision log cannot see defeats the point of having one.
 */
export function ResolveAnswerBlock({
  item,
  busy,
  size = 'md',
  onChoose,
}: {
  item: ResolveItem
  busy: boolean
  /** `sm` inside the ledger row, `md` in the drawer. */
  size?: 'md' | 'sm'
  onChoose: (choice: ResolveChoice, target?: number) => void
}) {
  const [picking, setPicking] = useState<ResolveChoice | null>(null)
  const options = targetOptions(item, picking?.target_source)

  return (
    <>
      <ResolveChoiceRow
        choices={item.choices}
        busy={busy}
        size={size}
        onChoose={(c) => (c.needs_target ? setPicking(c) : onChoose(c))}
      />

      {picking && (
        <div className="mt-2 border-t border-[var(--x-hair)] pt-2">
          <div className="flex flex-wrap items-baseline justify-between gap-2">
            <span className="text-xs text-[var(--x-slate)]">
              {picking.label}: pick the application this belongs to
            </span>
            <Btn variant="ghost" size={size} onClick={() => setPicking(null)}>
              Cancel
            </Btn>
          </div>
          {options.length === 0 ? (
            // Not a state a user should reach FROM THE QUEUE, where the
            // verb is eligible exactly when there are candidates and a
            // backend test pins the two together. (That equivalence is
            // queue-only: the search-filtered picker can legitimately
            // return an empty list with the verb still eligible, so this
            // wording would be wrong there.) Said plainly as the defect it
            // would be, rather than dressed as an ordinary empty result.
            <div className="mt-2">
              <EmptyText>
                This decision was offered with nothing to attach to, which is a
                bug rather than something you can resolve here.
              </EmptyText>
            </div>
          ) : (
            <div className="mt-2 flex flex-col items-start gap-1.5">
              {options.map((c) => (
                <Btn
                  key={c.id}
                  variant="outline"
                  size={size}
                  disabled={busy}
                  onClick={() => {
                    onChoose(picking, c.id)
                    setPicking(null)
                  }}
                >
                  <span className="text-left whitespace-normal">
                    {c.company_name ?? 'Unnamed application'}
                    {c.title ? ` · ${c.title}` : ''}
                    {c.applied_at ? (
                      <span className="text-[11px] text-[var(--x-ash)]">
                        {' '}
                        applied {fmtDateTime(c.applied_at)}
                      </span>
                    ) : null}
                  </span>
                </Btn>
              ))}
            </div>
          )}
        </div>
      )}
    </>
  )
}

/** The one label-register line under the title: who, when, what it was read as. */
function metaLine(item: ResolveItem): string {
  const parts: string[] = []
  if (item.message) {
    if (item.message.from_email) parts.push(item.message.from_email)
    if (item.message.classified_as)
      parts.push(`read as ${humanize(item.message.classified_as)}`)
    if (item.message.extracted_company)
      parts.push(item.message.extracted_company)
    if (item.message.extracted_title) parts.push(item.message.extracted_title)
  } else if (item.application) {
    if (item.application.stage) parts.push(humanize(item.application.stage))
    // "not on your board" is suppressed when `implies` is present, because
    // the clause under the verbs says the same thing.
    if (!item.application.on_board && !item.implies)
      parts.push('not on your board')
  }
  return parts.join(' · ')
}

/**
 * One thing waiting on a decision, as a ledger row.
 *
 * Composed from what the payload CARRIES rather than from `kind`: an item
 * with a message shows its sender and reading, one with a match shows the
 * matcher's method and confidence, and a kind this build has never heard
 * of still renders its heading, its rank reason and its verbs. That is the
 * same promise the choices array makes, applied to the row.
 *
 * Compact on purpose (the maintainer: the card version was "too uncondensed"):
 * the title, one meta line and the rank reason on the left, the verbs on
 * the right, and everything else (the message, the thread, the whole
 * application record, the matcher's rationale in full) behind the chevron
 * in the context drawer. The rationale is one tap away on the row itself
 * through a Hint, because it is the evidence for the very decision the
 * row asks for.
 */
export function ResolveItemRow({
  item,
  busy,
  error,
  onChoose,
  onOpenContext,
}: {
  item: ResolveItem
  busy: boolean
  /** Set when this item's own last answer failed; cleared on retry. */
  error?: string
  onChoose: (choice: ResolveChoice, target?: number) => void
  /** Opens the context drawer. Offered whenever there is context to show. */
  onOpenContext?: () => void
}) {
  const hasContext = Boolean(
    onOpenContext && (item.application || item.message),
  )
  const when =
    item.message?.sent_at ?? item.match?.created_at ?? item.action?.due_at
  const meta = metaLine(item)
  return (
    <Tr
      onOpen={hasContext ? onOpenContext : undefined}
      label={`Open ${itemTitle(item)}`}
      className="align-top"
    >
      <Td nowrap className="py-2 text-[var(--x-slate)] tabular-nums">
        {when ? fmtDateTime(when) : ''}
      </Td>
      <Td className="py-2">
        <span className="block text-[var(--x-ink)]">{itemTitle(item)}</span>
        {meta && <SubLine>{meta}</SubLine>}
        {item.match && (
          <SubLine>
            {/* The matcher's own words are the evidence for this decision,
                so they are one tap away here and in full in the drawer. */}
            {item.match.rationale ? (
              <span onClick={(e) => e.stopPropagation()}>
                <Hint text={item.match.rationale}>
                  matched by {humanize(item.match.method)}
                  {confidenceClause(item.match.confidence)}
                </Hint>
              </span>
            ) : (
              <>
                matched by {humanize(item.match.method)}
                {confidenceClause(item.match.confidence)}
              </>
            )}
          </SubLine>
        )}
        {/* The server's own sentence about why this ranks where it does.
            Rendered, never re-derived: the ranking lives on one side. */}
        <span className="block text-[11px] text-[var(--x-slate)]">
          {item.rank_reason}
        </span>
        {error && (
          <span className="block text-[11px] text-[var(--x-danger)]">
            {error}
          </span>
        )}
      </Td>
      <Td className="py-2">
        <Tag tone="quiet">{humanize(item.kind)}</Tag>
      </Td>
      {/* The verbs stop their own clicks (the row opens the drawer); the
          picker that a needs_target verb opens expands inside this cell. */}
      <Td className="py-2" onClick={(e) => e.stopPropagation()}>
        <ResolveAnswerBlock
          item={item}
          busy={busy}
          size="sm"
          onChoose={onChoose}
        />
        {item.implies && (
          <SubLine className="mt-1">{impliesClause(item.implies)}</SubLine>
        )}
        {/* Whether anything that arrives can ever close this. Empty is not
            a missing value, it is the statement that only the person can
            close it, and it renders as its own clause because these
            accumulate forever otherwise. */}
        {item.action && (
          <SubLine className="mt-1">
            {item.action.settles_on.length > 0
              ? `closes on its own when ${item.action.settles_on
                  .map(humanize)
                  .join(' or ')
                  .toLowerCase()} mail arrives`
              : 'nothing that arrives can close this'}
            {item.action.due_at && ` · due ${fmtDateTime(item.action.due_at)}`}
          </SubLine>
        )}
      </Td>
      {hasContext ? <RowChevron /> : <td className="w-8" />}
    </Tr>
  )
}

/**
 * != null, not truthiness: a confidence of exactly 0 is the strongest
 * disagreement signal and must not vanish. The value arrives as the
 * classifier's own string (e.g. "high") or a float; floats get two places
 * like the pipeline view.
 */
function confidenceClause(confidence: string | undefined): string {
  if (confidence == null) return ''
  const n = Number(confidence)
  return ` at ${Number.isFinite(n) ? n.toFixed(2) : confidence} confidence`
}
