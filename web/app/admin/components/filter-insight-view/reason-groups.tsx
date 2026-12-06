'use client'

import { useState } from 'react'
import Link from 'next/link'
import {
  ConnectionFooter,
  fetchListJson,
  Meter,
  quietLink,
  Skeleton,
  useConnection,
} from '../../ui/kit'
import { fmtInt, fmtPct } from '../../lib/format'
import type { GroupPhrasings, ReasonBucket } from '../../lib/api'

type Phrasing = GroupPhrasings['phrasings'][number]
import { drillHref } from './drill'
import { BASE_PATH } from '@/lib/base-path'

/**
 * Whether the model essentially never reused a sentence in this bucket,
 * derived from the two counts the payload already carries rather than
 * asserted from a corpus-wide figure. Near-equal distinct phrasings and
 * decisions IS the claim, and stating it per group keeps it true when the
 * corpus changes and when one group behaves unlike the rest.
 */
function rarelyRepeats(b: ReasonBucket): boolean {
  return b.decisions > 0 && b.distinct_phrasings / b.decisions >= 0.9
}

/**
 * Verbatim model output about real employers. The attribution sits ON the
 * quotes rather than in a paragraph elsewhere on the page, because these
 * read as claims about a company if anything separates them from their
 * source: a company-tier rationale in particular states what the model
 * concluded, never what the employer is.
 *
 * The caption also has to say where the sample came from, and specifically
 * has to REFUSE a significance the selection does not have. Only 30 of the
 * corpus's 14,050 distinct phrasings repeat at all: the model writes a
 * near-unique sentence every time, so there is no meaningful frequency
 * ranking and "the most common three" would be false. They are a sample.
 * Saying so is the point, because "3 of 159" alone invites the reader to
 * assume they are typical.
 */
function ExampleList({ bucket }: { bucket: ReasonBucket }) {
  if (bucket.examples.length === 0) return null
  return (
    <div className="mt-2 border-l border-[var(--x-hair)] pl-3">
      <p className="text-[11px] leading-relaxed text-[var(--x-ash)]">
        {fmtInt(bucket.examples.length)} of {fmtInt(bucket.distinct_phrasings)}{' '}
        distinct phrasings across {fmtInt(bucket.decisions)} rejections
        {rarelyRepeats(bucket)
          ? ', so the model almost never reused a sentence here and these are a sample rather than the most common'
          : ', a sample rather than the most common'}
        . Quoted as its rationale, not as a finding about the employer.
      </p>
      <ul className="mt-1 space-y-1">
        {bucket.examples.map((ex, i) => (
          <li key={i} className="text-xs leading-relaxed text-[var(--x-ash)]">
            &ldquo;{ex}&rdquo;
          </li>
        ))}
      </ul>
    </div>
  )
}

/**
 * Every distinct phrasing in a group, with its count, paged.
 *
 * The maintainer asked to see all of them for a group rather than a sample,
 * and the counts are what make the list answer that question rather than just
 * being longer: near-unity counts show the model writing a fresh sentence
 * every time, which is what the grouping is collapsing.
 *
 * Falls back to the sample already in the page payload when the endpoint
 * is not deployed, so the expansion degrades to what it used to show
 * rather than to an error.
 */
function PhrasingList({
  bucket,
  promptHash,
  groupKey,
}: {
  bucket: ReasonBucket
  promptHash: string
  /** The residual bucket drills as 'ungrouped', like any named group. */
  groupKey: string
}) {
  const list = useConnection<Phrasing>({
    query: JSON.stringify([promptHash, groupKey]),
    // A phrasing is unique within its group, which is what this lists.
    nodeKey: (r) => r.phrasing,
    fetchPage: (after, first, signal) => {
      const q = new URLSearchParams({
        prompt_hash: promptHash,
        group: groupKey,
        first: String(first),
      })
      if (after) q.set('after', after)
      return fetchListJson(`${BASE_PATH}/admin/api/phrasings?${q}`, signal)
    },
  })
  const rows = list.nodes

  // Only the deliberate 404 means the endpoint has not shipped, and then
  // the expansion degrades to the sample it used to show.
  if (list.status === 'missing') return <ExampleList bucket={bucket} />
  if (list.status === 'loading' && rows.length === 0) {
    return <Skeleton className="mt-2 h-24 w-full rounded" />
  }

  return (
    <div className="mt-2 border-l border-[var(--x-hair)] pl-3">
      {rows.length > 0 && (
        <p className="text-[11px] leading-relaxed text-[var(--x-ash)]">
          {/* Always numerator and denominator: a truncated list that does
              not say it is truncated is the failure this page keeps
              avoiding. */}
          Showing {fmtInt(rows.length)} of{' '}
          {fmtInt(list.total ?? bucket.distinct_phrasings)} distinct phrasings
          across {fmtInt(bucket.decisions)} rejections, each with the decisions
          it accounts for
          {rarelyRepeats(bucket) &&
            ': almost every one is worded differently, which is the variation the group is collapsing'}
          . Quoted as the model&apos;s rationale, not as findings about the
          employers.
        </p>
      )}
      <ul className="mt-1 space-y-1">
        {rows.map((r) => (
          <li key={r.phrasing} className="flex gap-2">
            <span className="w-8 shrink-0 text-right text-[11px] text-[var(--x-ash)] tabular-nums">
              {fmtInt(r.decisions)}
            </span>
            <span className="text-xs leading-relaxed text-[var(--x-ash)]">
              &ldquo;{r.phrasing}&rdquo;
            </span>
          </li>
        ))}
        {/* The next page's lines, reserved while it is on its way. */}
        {list.loadingMore &&
          Array.from({ length: 3 }, (_, i) => (
            <li key={`skeleton-${i}`} aria-hidden className="flex gap-2 py-0.5">
              <Skeleton className="h-3 w-8 shrink-0" />
              <Skeleton className="h-3 w-3/4" />
            </li>
          ))}
      </ul>
      <ConnectionFooter
        list={list}
        noun="phrasings"
        empty="No phrasings recorded for this group."
        className="mt-1 border-t-0 px-0"
      />
    </div>
  )
}

export function GroupRow({
  label,
  bucket,
  groupKey,
  promptHash,
  rejected,
  max,
}: {
  label: string
  bucket: ReasonBucket
  /** Taxonomy key for the drill-through; absent for the residual bucket. */
  groupKey?: string
  /** The prompt version this count was computed over. The link is wrong
   *  without it: the count is scoped to one version, so an unscoped link
   *  would open the same reason group across all of them. */
  promptHash: string
  rejected: number
  max: number
}) {
  const [open, setOpen] = useState(false)
  const count = (
    <span className="tabular-nums">
      {fmtInt(bucket.decisions)} of {fmtInt(rejected)}
    </span>
  )
  return (
    <div className="py-2">
      {/* No fixed column widths. A w-40 label beside a w-44 count needed
          400px before padding, so at 390px this row forced the whole
          drawer wider than the viewport and clipped every paragraph in it,
          not only this one. Label and count share a line and the bar spans
          beneath: no breakpoint, and full-width bars compare better. */}
      <div className="flex items-baseline gap-3 text-xs">
        <button
          type="button"
          onClick={() => setOpen((o) => !o)}
          className={`min-w-0 flex-1 truncate text-left text-[var(--x-ink)] ${quietLink}`}
        >
          {label}
        </button>
        <span className="shrink-0 whitespace-nowrap text-[var(--x-slate)]">
          {groupKey ? (
            <Link
              href={drillHref(promptHash, { group: groupKey })}
              className={quietLink}
            >
              {count}
            </Link>
          ) : (
            count
          )}{' '}
          <span className="text-[var(--x-ash)]">
            ({fmtPct(bucket.decisions, rejected)})
          </span>
        </span>
      </div>
      {/* Scaled to the largest group, not to the rejection total: the
          groups overlap, and a bar scaled to the denominator invites
          reading the set as parts of a whole. Rank is the honest visual
          comparison; the exact share is printed above it. */}
      <Meter
        value={bucket.decisions}
        max={max}
        aria-label={`Rejections attributed to ${label}, relative to the largest group`}
      />
      <div className="mt-1 text-[11px] text-[var(--x-ash)] tabular-nums">
        {fmtInt(bucket.distinct_jobs)} jobs ·{' '}
        {fmtInt(bucket.distinct_phrasings)} distinct phrasings
        {bucket.evidence_missing_decisions !== null && (
          <> · {fmtInt(bucket.evidence_missing_decisions)} on absent data</>
        )}
      </div>
      {open && (
        <div className="mt-2">
          {/* The toggle button above truncates the label; this is the
              untruncated copy, reachable by the same tap that opens it. */}
          <p className="text-xs leading-relaxed text-[var(--x-ink)]">{label}</p>
          <PhrasingList
            bucket={bucket}
            promptHash={promptHash}
            groupKey={groupKey ?? 'ungrouped'}
          />
        </div>
      )}
    </div>
  )
}
