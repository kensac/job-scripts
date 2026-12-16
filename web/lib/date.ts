// Display date formatting: the site's one set of toLocaleDateString options.

const DATE_PRESETS = {
  // "Aug 2026"
  monthYear: { year: 'numeric', month: 'short' },
  // "August 2026"
  longMonthYear: { year: 'numeric', month: 'long' },
  // "Aug 15, 2026"
  mediumDate: { year: 'numeric', month: 'short', day: 'numeric' },
} satisfies Record<string, Intl.DateTimeFormatOptions>

export type DatePreset = keyof typeof DATE_PRESETS

/**
 * Format a date for display. The output must not depend on where it runs:
 * these strings are rendered on the server and then hydrated in the browser,
 * and any difference is a hydration mismatch that makes React throw the
 * server HTML away. So the locale is fixed to `en-US` (pass another one only
 * for output that is never server-rendered), and a date-only string such as
 * `2025-07-27` is formatted in UTC. JavaScript parses a date-only string as
 * UTC midnight, so formatting it in the viewer's time zone showed the previous
 * day anywhere west of Greenwich (and a different day from the server's).
 */
export function formatDate(
  date: string | number | Date,
  preset: DatePreset = 'mediumDate',
  locale: string | string[] = 'en-US',
): string {
  const dateOnly = typeof date === 'string' && DATE_ONLY.test(date)
  return new Date(date).toLocaleDateString(locale, {
    ...DATE_PRESETS[preset],
    ...(dateOnly && { timeZone: 'UTC' }),
  })
}

const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/

/**
 * The day a job board posted something, for views rendered in the browser
 * only (it reads the viewer's time zone, so server-rendered output must not
 * use it; see `formatDate`).
 *
 * Boards give either a day or a moment. A day is stored as midnight UTC, and
 * is that calendar day wherever the viewer is. A moment is the viewer's local
 * day, like every other timestamp on the page: Robinhood's 03:03 UTC on
 * Dec 15 is 10:03 PM on Dec 14 in New York, the day Date Added shows for the
 * same posting.
 */
export function formatPostedDate(
  value: string,
  preset: DatePreset = 'mediumDate',
): string {
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  const wholeDay =
    DATE_ONLY.test(value) ||
    (date.getUTCHours() === 0 &&
      date.getUTCMinutes() === 0 &&
      date.getUTCSeconds() === 0 &&
      date.getUTCMilliseconds() === 0)
  return date.toLocaleDateString('en-US', {
    ...DATE_PRESETS[preset],
    ...(wholeDay && { timeZone: 'UTC' }),
  })
}
