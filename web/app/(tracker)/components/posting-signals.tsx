'use client'

import { SectionLabel, Signal } from '@/app/admin/ui/kit'
import { fmtInt } from '@/app/admin/lib/format'
import type { JobSignals } from '@/lib/jobs/tracker/types'

/**
 * The posting-intelligence pane: possibilities, not facts. Each signal is
 * one sentence with the hedge as a clause; an absent signal costs zero
 * pixels, and the section itself (header included) renders only when at
 * least one signal exists - `signals: {}` is a normal case, not an error.
 */
export function PostingSignals({ signals }: { signals?: JobSignals }) {
  if (
    !signals?.board_reliability &&
    !signals?.posting_age &&
    !signals?.repost
  ) {
    return null
  }
  return (
    <div>
      <SectionLabel>About this posting</SectionLabel>
      <div className="mt-2 space-y-2">
        {signals.posting_age && (
          <Signal>
            {/* Date arithmetic only: "still listed" would lean on feed
                state, which some boards never clear. */}
            {signals.posting_age.days_listed === 0
              ? 'Posted today.'
              : `Posted ${signals.posting_age.days_listed} day${signals.posting_age.days_listed === 1 ? '' : 's'} ago.`}
          </Signal>
        )}
        {signals.board_reliability && (
          <Signal>
            {/* Board history, never a claim about THIS posting. The counts
                are the evidence, inline. "This board", not the source's
                internal name, which already sits under the title; and
                zero reads as "None", since "0 of 46 ... closed" read as a
                warning about a board whose postings were all open. */}
            {signals.board_reliability.dead_on_arrival === 0
              ? `None of the ${fmtInt(signals.board_reliability.sample_n)}`
              : `${fmtInt(signals.board_reliability.dead_on_arrival)} of ${fmtInt(signals.board_reliability.sample_n)}`}{' '}
            postings from this board were already closed the first time we
            checked them.
          </Signal>
        )}
        {signals.repost && (
          <Signal>
            {/* The server filtered out syndication and same-day noise; the
                text-match caveat is the uncertainty that remains. */}
            This title has appeared under {signals.repost.url_count} URLs from
            this board over {signals.repost.span_days} day
            {signals.repost.span_days === 1 ? '' : 's'} (a text match on company
            and title, not verified corporate identity).
          </Signal>
        )}
      </div>
    </div>
  )
}
