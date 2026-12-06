import { fmtCompYearly } from '@/app/admin/lib/format'
import type { RecommendationPay } from '@/lib/jobs/tracker/types'

/**
 * `match` is the share of the person's pool a posting ranks above, so the
 * posting sits in the top `1 - match` of it. One decimal, and never "top
 * 0%": the best posting in a pool of a thousand is in the top 0.1%.
 */
export function topShareLabel(match: number): string {
  const pct = Math.max(0.1, Math.round((1 - match) * 1000) / 10)
  return `top ${pct.toFixed(1)}%`
}

/** A 0..1 share as a percent, one decimal only where it carries one. */
export function shareLabel(share: number): string {
  const pct = Math.round(share * 1000) / 10
  return `${Number.isInteger(pct) ? pct.toFixed(0) : pct.toFixed(1)}%`
}

/**
 * The yearly pay figure, the board's way: the API normalises to a yearly
 * amount, and the board reads an unstated currency as dollars (see the
 * comp column in jobs-grid/columns.tsx). Empty when there is no figure.
 */
export function payLabel(pay: RecommendationPay | null): string {
  if (!pay) return ''
  const yearly = fmtCompYearly(pay.min, pay.max, pay.currency ?? 'USD')
  return yearly ? `${yearly}/yr` : ''
}

/**
 * The status the Applied button writes: the first status the board serves
 * (`GET /user/jobs/options`, which lists the server's DEFAULT_STATUSES in
 * funnel order before anything else in use). Null while there is no served
 * list, so the button cannot write a status the server never offered.
 */
export function appliedStatus(
  statuses: readonly string[] | null,
): string | null {
  return statuses?.[0] ?? null
}

/**
 * The board status a person gives a posting that is not for them, by the
 * server's name for it (core.taste.NOT_FOR_ME in job-scripts): the taste
 * model's one true negative, distinct from "No Longer Interested".
 */
const NOT_FOR_ME = 'Not For Me'

/**
 * The status the "Not for me" button writes, only when the board serves
 * it. An API that does not list it gets no button, rather than a write of
 * a status it never offered.
 */
export function notForMeStatus(
  statuses: readonly string[] | null,
): string | null {
  return statuses?.find((s) => s === NOT_FOR_ME) ?? null
}
