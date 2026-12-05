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
