import Link from 'next/link'
import { DrawerSection, Field, quietLink, Signal } from '../../ui/kit'
import { fmtDateTime, fmtInt, fmtPct } from '../../lib/format'
import type {
  FilterInsights,
  PromptVersionInsight,
  ReasonGroup,
} from '../../lib/api'
import { drillHref } from './drill'
import { DroppedPostings } from './dropped-postings'
import { GroupRow } from './reason-groups'

export function VersionDetail({
  v,
  criterion,
  selection,
  minDecisions,
}: {
  v: PromptVersionInsight
  criterion: FilterInsights['evidence_missing_criterion']
  selection: FilterInsights['examples_selection']
  minDecisions: number
}) {
  const t = v.totals
  const labels =
    v.groups.reduce((s, g) => s + g.decisions, 0) + v.ungrouped.decisions
  const max = Math.max(
    ...v.groups.map((g) => g.decisions),
    v.ungrouped.decisions,
    1,
  )
  // Groups are computed over rejections that RECORDED a reason, which is a
  // smaller population than all rejections: the batched paths recorded none
  // between 27 August and the fix. Dividing by `rejected` understates every
  // share by that gap, which on the live corpus is 2,779 against 4,555.
  const reasoned = t.rejected_with_reason ?? t.rejected
  const reasonGap = t.rejected - reasoned
  const byKey = new Map(v.groups.map((g) => [g.key, g]))
  const siblings = Object.entries(v.sibling_hashes_by_name).filter(
    ([, n]) => n > 0,
  )
  const hasBreakdown =
    reasoned > 0 && (v.groups.length > 0 || v.ungrouped.decisions > 0)
  const below = byKey.get('pay_below')
  const undisclosed = byKey.get('pay_undisclosed')

  return (
    <div className="space-y-4">
      <div>
        <div className="text-xs text-[var(--x-ash)]">
          {v.first_seen && v.last_seen && (
            <>
              {fmtDateTime(v.first_seen)} to {fmtDateTime(v.last_seen)}
            </>
          )}
        </div>

        {/* The drawer title shows only a 12-char slice of the hash; the
            full value has to be reachable somewhere that is not a hover. */}
        <div className="mt-2">
          <Field
            label="Prompt hash"
            value={<span className="font-mono break-all">{v.prompt_hash}</span>}
          />
        </div>

        {/* Signal carries no outer margin by design, so a stack of them
            needs a rhythm container or the claims run together into one
            paragraph. Separate claims, separate lines. */}
        <div className="mt-3 space-y-2">
          {/* Who owns it, a determinate state rather than a nullable name. */}
          {v.owner.state === 'resolved' && v.owner.users[0] && (
            <Signal>
              {/* An email is one unbreakable token: at 390px it widens the
                  whole drawer and every paragraph in it clips at the
                  viewport edge, which reads as a rendering failure rather
                  than as a long address. */}
              This prompt text is the current filter of{' '}
              <span className="break-all">{v.owner.users[0].email}</span>.
            </Signal>
          )}
          {v.owner.state === 'shared' && (
            <Signal>
              {fmtInt(v.owner.user_count)} users independently hold identical
              filter text:{' '}
              <span className="break-all">
                {v.owner.users.map((u) => u.email).join(', ')}
              </span>
              .
            </Signal>
          )}
          {v.owner.state === 'unknown' && (
            <Signal hedged>
              No current filter has this prompt text, so its verdicts are
              unattributed: it was edited or deleted, and the log cannot tell
              which.
            </Signal>
          )}

          {/* Per name, because one prompt can carry several names at once and
            each was edited a different number of times. */}
          {siblings.length > 0 && (
            <Signal evidence="a row is keyed on the prompt itself, so no figure here blends two prompts">
              {siblings.length === 1
                ? `The name ${siblings[0][0]} is also carried by `
                : 'These names are also carried by other prompt versions in this window: '}
              {siblings
                .map(([name, n]) =>
                  siblings.length === 1
                    ? `${fmtInt(n)} other prompt version${n === 1 ? '' : 's'}`
                    : `${name} by ${fmtInt(n)} more`,
                )
                .join(', ')}
              . Those are counted separately.
            </Signal>
          )}
        </div>
      </div>

      {/* The headline fact: how much of what it saw it let through. */}
      <DrawerSection>
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <span className="text-[26px] font-light tracking-tight text-[var(--x-ink)] tabular-nums">
            {fmtInt(t.passed)}
          </span>
          <span className="text-sm text-[var(--x-ink)]">
            of {fmtInt(t.evaluated)} decisions passed (
            {fmtPct(t.passed, t.evaluated)})
          </span>
        </div>
        <div className="mt-2">
          <Signal
            evidence={`over ${fmtInt(t.distinct_jobs_evaluated)} distinct jobs; re-evaluation appends, so decisions exceed jobs`}
          >
            {fmtInt(t.rejected)} rejections, covering{' '}
            {fmtInt(t.distinct_jobs_rejected)} distinct jobs.
          </Signal>
        </div>
      </DrawerSection>

      {/* Real postings before rationale statistics: the question the
          drawer opens for is "what did this filter throw away". */}
      {t.rejected > 0 && <DroppedPostings promptHash={v.prompt_hash} />}

      {!v.sufficient ? (
        <DrawerSection>
          <Signal hedged>
            {fmtInt(t.rejected)} rejections, below the {fmtInt(minDecisions)} a
            breakdown needs to mean anything.
          </Signal>
        </DrawerSection>
      ) : (
        <>
          {/* The header renders only when there is a breakdown under it: a
              section title over nothing reads as a failed load, and a
              version that rejected nothing has no rationales to show. */}
          {hasBreakdown && (
            <DrawerSection label="What the model said it was rejecting for">
              {/* Without this the page says "of 2,779" under a heading
                  saying 4,555 rejections and leaves the reader to guess
                  which number is wrong. Neither is: the difference is
                  rejections that recorded no reason, and a share computed
                  over all of them would be understated rather than more
                  complete. */}
              {/* TRANSITIONAL. The admin endpoint DOES send
                  rejected_with_reason (API #257, verified at origin/main:
                  the query comments that dividing by `rejected` understates
                  a group). This branch covers a deploy that predates it,
                  where the denominator falls back to all rejections and
                  every share is therefore a lower bound. It removes itself
                  the moment a non-null value arrives. */}
              {t.rejected_with_reason === null && (
                <Signal>
                  These shares are over all {fmtInt(t.rejected)} rejections,
                  including any that recorded no reason at all, so each is a
                  lower bound rather than a share of what was classified.
                </Signal>
              )}
              {reasonGap > 0 && (
                <Signal>
                  {fmtInt(reasonGap)} of these {fmtInt(t.rejected)} rejections
                  recorded no reason at all, so the breakdown below is over the{' '}
                  {fmtInt(reasoned)} that did. Ordinary filter runs, live and
                  batched, store no reason (none is asked for; Explain on a
                  verdict fetches one), so this share grows over time and is not
                  a failure.
                </Signal>
              )}
              <Signal evidence="counts of the model's own stated rationales, not findings about the postings">
                These {fmtInt(reasoned)} rejections carry {fmtInt(labels)}{' '}
                reason labels, {(labels / Math.max(1, reasoned)).toFixed(2)}{' '}
                each, so the counts below do not sum to the total
                {labels > reasoned
                  ? ': a rejection usually cites more than one thing'
                  : ''}
                .
              </Signal>
              <div className="mt-3">
                {v.groups.map((g: ReasonGroup) => (
                  <GroupRow
                    key={g.key}
                    label={g.label}
                    groupKey={g.key}
                    promptHash={v.prompt_hash}
                    bucket={g}
                    rejected={reasoned}
                    max={max}
                  />
                ))}
                {v.ungrouped.decisions > 0 && (
                  <GroupRow
                    label="Not classified"
                    promptHash={v.prompt_hash}
                    bucket={v.ungrouped}
                    rejected={reasoned}
                    max={max}
                  />
                )}
              </div>
              {/* Said once for the section rather than under every group,
                  and rendered from the payload rather than from prose here,
                  so the account of how the sample was chosen cannot drift
                  from how it is actually chosen. */}
              {selection && (
                <p className="mt-3 text-[11px] leading-relaxed text-[var(--x-ash)]">
                  Expanding a reason lists its phrasings as a {selection.method}{' '}
                  ordered by {selection.ordered_by}, not a frequency ranking.
                </p>
              )}
            </DrawerSection>
          )}

          {/* The tuning question, stated as two readings and settled as
              neither: this page cannot see the postings, only the prose. */}
          {t.evidence_missing_decisions !== null && t.rejected > 0 && (
            <DrawerSection label="Rejected on absent data">
              <div className="space-y-2">
                <Signal
                  hedged
                  evidence={
                    criterion
                      ? `${criterion.method.replace(/_/g, ' ')} over model prose, ${criterion.phrases.length} phrases; a heuristic, not a classifier`
                      : 'a phrase match over model prose, not a classifier'
                  }
                >
                  In{' '}
                  {/* The page's headline number, and the one a reader is
                      most likely to want the rows behind. It sits inside
                      the prose because that is where the claim is made;
                      leaving it as the only unclickable count would be
                      the exact complaint this page answers. */}
                  <Link
                    href={drillHref(v.prompt_hash, { evidenceMissing: true })}
                    className={quietLink}
                  >
                    {fmtInt(t.evidence_missing_decisions)}
                  </Link>{' '}
                  of these {fmtInt(t.rejected)} rejections the model could not
                  confirm what it needed rather than finding it wanting, which
                  may mean the postings omitted it or that the filter is
                  deciding without the input it asked for.
                </Signal>
                {below && undisclosed && (
                  <Signal hedged>
                    On pay, {fmtInt(below.decisions)} rejections cite a stated
                    figure that fell short and {fmtInt(undisclosed.decisions)}{' '}
                    cite a figure the posting never gave, and only the second is
                    the filter deciding without its input.
                  </Signal>
                )}
              </div>
            </DrawerSection>
          )}
        </>
      )}
    </div>
  )
}
