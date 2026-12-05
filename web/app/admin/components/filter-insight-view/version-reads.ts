import { fmtInt } from '../../lib/format'
import type { PromptOwner, PromptVersionInsight } from '../../lib/api'

/** Names when the log still has them, the hash when it has outlived them.
 *  Every name, for the detail heading and for sorting. */
export function identityOf(v: PromptVersionInsight): string {
  return v.filter_names.length > 0
    ? v.filter_names.join(' / ')
    : v.prompt_hash.slice(0, 12)
}

/**
 * The same identity for a table cell, which is the narrow column of a
 * two-column split. One prompt genuinely carries three names in the live
 * corpus (the naming convention changed mid-corpus), and joining those
 * would push the numeric columns off their own table. The count of the
 * rest is kept rather than dropped, so the cell says a name was not the
 * only one instead of silently showing one of three; the detail panel
 * beside it lists them all.
 */
export function shortIdentity(v: PromptVersionInsight): {
  primary: string
  rest: number
} {
  return {
    primary:
      v.filter_names.length > 0
        ? v.filter_names[0]
        : v.prompt_hash.slice(0, 12),
    rest: Math.max(0, v.filter_names.length - 1),
  }
}

/** Share of a row's rejections decided on absent data, for ranking. Null
 *  rather than zero when the API has not shipped the field: an unmeasured
 *  row must sort as unknown, not as clean. */
export function absentShare(v: PromptVersionInsight): number | null {
  const em = v.totals.evidence_missing_decisions
  if (em === null || v.totals.rejected <= 0) return null
  return em / v.totals.rejected
}

/**
 * Rejection rate over what the filter saw; null below any decisions.
 */
export function rejectRate(v: PromptVersionInsight): number | null {
  return v.totals.evaluated > 0 ? v.totals.rejected / v.totals.evaluated : null
}

/** The groups a row cites most, as (label, share of reasoned rejections). */
export function topReasons(
  v: PromptVersionInsight,
  n = 3,
): Array<{ label: string; share: number; key: string }> {
  const reasoned = v.totals.rejected_with_reason ?? v.totals.rejected
  if (reasoned <= 0) return []
  return [...v.groups]
    .sort((a, b) => b.decisions - a.decisions)
    .slice(0, n)
    .filter((g) => g.decisions > 0)
    .map((g) => ({ label: g.label, key: g.key, share: g.decisions / reasoned }))
}

/**
 * The one sentence a row is for: what this filter does with what it sees.
 * A ledger of counts made the reader do this arithmetic per row; the
 * sentence does it once, in words, so a filter that rejects nine in ten
 * for seniority reads as exactly that at a glance (Kanishk: the page as
 * it was gave no reason to open it).
 */
export function readOf(v: PromptVersionInsight): string {
  const t = v.totals
  if (t.evaluated === 0) return 'No decisions in this window.'
  const rate = rejectRate(v) ?? 0
  const parts: string[] = []
  parts.push(
    rate >= 0.995
      ? 'Rejects everything it sees'
      : rate <= 0.005
        ? 'Passes everything it sees'
        : `Rejects ${Math.round(rate * 100)}% of what it sees`,
  )
  const top = topReasons(v, 2)
  if (top.length > 0 && v.sufficient) {
    parts[0] += `, mostly ${top
      .map((r) => `${r.label.toLowerCase()} (${Math.round(r.share * 100)}%)`)
      .join(' and ')}`
  }
  const absent = absentShare(v)
  if (absent !== null && t.rejected > 0 && absent >= 0.05) {
    const inN = Math.max(2, Math.round(1 / absent))
    parts.push(
      absent >= 0.5
        ? `most of its rejections cite data the posting never gave`
        : `1 in ${inN} of its rejections cites data the posting never gave`,
    )
  }
  return parts.join('; ') + '.'
}

export function ownerLabel(owner: PromptOwner): string {
  if (owner.state === 'resolved') return owner.users[0]?.email || 'one user'
  if (owner.state === 'shared') return `${fmtInt(owner.user_count)} users`
  return 'unattributed'
}
