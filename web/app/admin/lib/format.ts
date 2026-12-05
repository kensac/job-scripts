export function fmtInt(n: number | null | undefined): string {
  if (n === null || n === undefined) return ''
  return n.toLocaleString()
}

export function fmtCost(n: number | null | undefined): string {
  if (n === null || n === undefined) return ''
  // Sub-dollar costs keep the extra precision; real money reads like money.
  // Exactly zero is neither: four decimals on nothing reads as a rounding
  // artefact rather than as the absence it is.
  if (n === 0) return '$0.00'
  return `$${n.toFixed(n < 1 ? 4 : 2)}`
}

export function fmtDateTime(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  // Compact ledger style: no seconds, and no year unless it is not this
  // one ("Aug 24, 10:02 PM", "Aug 24, 2020, 10:02 PM").
  return d.toLocaleString(undefined, {
    month: 'short',
    day: 'numeric',
    year: d.getFullYear() === new Date().getFullYear() ? undefined : 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

/** Date only, for spans where the clock is noise ("Aug 27"). */
export function fmtDay(iso: string | null | undefined): string {
  if (!iso) return ''
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

/**
 * Compact age: "now", "3m", "2h 10m", "1d 4h". Hoisted from two divergent
 * copies (queue and dashboard); this keeps the queue version's behaviour
 * (the "now" case under a minute, and the remainder on the hour/day
 * cases) since it is strictly more informative than the dashboard's,
 * which dropped both.
 */
export function fmtAge(iso: string | null | undefined): string {
  if (!iso) return ''
  const ms = Date.now() - Date.parse(iso)
  if (Number.isNaN(ms) || ms < 0) return ''
  const m = Math.floor(ms / 60000)
  if (m < 1) return 'now'
  if (m < 60) return `${m}m`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h}h ${m % 60}m`
  return `${Math.floor(h / 24)}d ${h % 24}h`
}

/** `fmtAge` as a phrase: "just now", "3m ago". '' when there is no time. */
export function fmtAgo(iso: string | null | undefined): string {
  const age = fmtAge(iso)
  if (!age) return ''
  return age === 'now' ? 'just now' : `${age} ago`
}

/** `part` as a percent of `whole` to one decimal, '' when `whole` is not
 *  positive. Display only: it accompanies a count, never replaces it. */
export function fmtPct(part: number, whole: number): string {
  if (whole <= 0) return ''
  return `${((part / whole) * 100).toFixed(1)}%`
}

export function fmtDuration(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return ''
  if (ms < 1000) return `${ms} ms`
  return `${(ms / 1000).toFixed(1)} s`
}

// Status hues live in the kit (Tag tones + statusTone/taskTone); this file
// keeps only value formatting.

/** "not_applied" -> "Not applied": raw status keys read as labels. */
export function humanize(s: string | null | undefined): string {
  if (!s) return ''
  const t = s.replace(/_/g, ' ')
  return t.charAt(0).toUpperCase() + t.slice(1)
}

/**
 * A yearly compensation range, so every row in the column is the same unit.
 * The API normalises hourly/weekly/monthly pay to a yearly figure in
 * comp_min/comp_max; comp_text is what the posting literally said and is not
 * comparable across rows ("$45/hr" beside "$120k"). Rendering the normalised
 * number is also what makes the column agree with its own sort, which keys on
 * comp_max.
 *
 * Returns '' when there is no yearly equivalent - a one-off stipend, or a
 * posting whose pay period could not be determined. Showing nothing is
 * correct there; showing the raw amount would imply a salary it never stated.
 */
export function fmtCompYearly(
  min: number | null | undefined,
  max: number | null | undefined,
  /**
   * The posting's own currency. REQUIRED, and deliberately not defaulted to
   * dollars: only 452 of 11,442 extracted amounts carry one, so a formatter
   * that assumes USD stamps a symbol on 96% of rows that never stated it.
   *
   * 'USD' prints $; any other code prints the amount bare with the code
   * beside it; null or undefined prints the amount BARE with no unit,
   * because an amount whose currency was never captured is not a dollar
   * figure. A caller that genuinely knows its rows are dollars passes 'USD'
   * explicitly, which puts the assumption at the call site where it can be
   * seen and revisited rather than inside the formatter where it cannot.
   */
  currency: string | null | undefined,
): string {
  const lo = typeof min === 'number' && min > 0 ? min : null
  const hi = typeof max === 'number' && max > 0 ? max : null
  if (lo === null && hi === null) return ''
  const usd = currency === 'USD'
  const k = (n: number) => {
    const amount =
      n >= 1000 ? `${Math.round(n / 1000).toLocaleString()}k` : `${n}`
    return usd ? `$${amount}` : amount
  }
  const range =
    lo !== null && hi !== null && lo !== hi
      ? `${k(lo)}\u2013${k(hi)}`
      : k((lo ?? hi) as number)
  return usd || !currency ? range : `${range} ${currency}`
}

/** Month + day alone (for tight per-day readouts), with the same
 *  local-midnight pin as fmtDate. The older fmtDay parsed the ISO string
 *  raw and shifted a day west of UTC; page-local copies grew to dodge
 *  it, which is the drift this one retires. */
export function fmtDayLocal(day: string): string {
  const d = new Date(`${day.slice(0, 10)}T00:00:00`)
  if (Number.isNaN(d.getTime())) return day
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}

/**
 * A date-only value as a local date, with no invented time.
 *
 * `fmtDateTime` on a DATE column reads as false precision and can be off by a
 * day: the API sends `2026-05-02` for a repost's first posting and for a last
 * applied date, and parsing that as an instant puts it at UTC midnight, which
 * renders as the previous evening in a western timezone. Slicing to the date
 * part and pinning it to local midnight keeps the day the API meant.
 */
export function fmtDate(value: string | null | undefined): string {
  if (!value) return ''
  const d = new Date(`${value.slice(0, 10)}T00:00:00`)
  if (Number.isNaN(d.getTime())) return value
  return d.toLocaleDateString(undefined, {
    month: 'short',
    day: 'numeric',
    year: 'numeric',
  })
}

/** The sentence in a job-scripts route's error body. Routes that reword a
 * refusal send `{error: string}`; `adminErrorResponse` sends the API's own
 * `{error: {code, message}}`. */
export function errorMessage(payload: unknown): string | undefined {
  const error = (payload as { error?: unknown } | null)?.error
  if (typeof error === 'string') return error
  const message = (error as { message?: unknown } | null | undefined)?.message
  return typeof message === 'string' ? message : undefined
}
