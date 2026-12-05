export type ColumnFilter = {
  field: string
  operator: string
  value?: string | null
}
export type FilterField = {
  key: string
  label: string
  kind: 'text' | 'date' | 'number' | 'boolean' | 'place'
  operators: string[]
}
/** A pick the board counted (the list's `facets.place` / `facets.company`). */
export type FacetValue = { value: string; count: number }

// The board query protocol accepts at most 32 AND conditions.
export const MAX_COLUMN_FILTERS = 32

export function readColumnFilters(value: unknown): ColumnFilter[] {
  const parsed: unknown = typeof value === 'string' ? JSON.parse(value) : value
  if (
    !Array.isArray(parsed) ||
    parsed.length > MAX_COLUMN_FILTERS ||
    parsed.some(
      (rule) =>
        !rule ||
        typeof rule !== 'object' ||
        typeof rule.field !== 'string' ||
        typeof rule.operator !== 'string' ||
        (rule.value != null && typeof rule.value !== 'string'),
    )
  )
    throw new Error('This view contains invalid column filters.')
  return parsed
}

export const operatorLabels: Record<string, string> = {
  contains: 'contains',
  not_contains: 'does not contain',
  equals: 'is',
  not_equals: 'is not',
  gte: 'at least / on or after',
  lte: 'at most / on or before',
  any_of: 'is any of',
  none_of: 'is none of',
  is_empty: 'is empty',
  is_not_empty: 'is not empty',
}

export function columnFilterLabel(
  rule: ColumnFilter,
  fields: FilterField[],
): string {
  const field = fields.find((item) => item.key === rule.field)
  const value = LIST_OPERATORS.includes(rule.operator)
    ? listValues(rule)
        .map((v) => (rule.field === 'place' ? placeLabel(v) : v))
        .join(' or ')
    : rule.value
  if (rule.field === 'place')
    return `${rule.operator === 'none_of' ? 'Not in' : 'In'} ${value}`
  return `${field?.label ?? rule.field} ${operatorLabel(rule.operator, field?.kind)}${value == null ? '' : ` ${value}`}`
}

/** Operators whose value is a JSON array: OR within, the server's
 *  any_of / none_of. */
export const LIST_OPERATORS = ['any_of', 'none_of']

/** The picks a list condition holds; [] for anything else. */
export function listValues(rule: ColumnFilter | undefined): string[] {
  if (!rule?.value || !LIST_OPERATORS.includes(rule.operator)) return []
  try {
    const parsed: unknown = JSON.parse(rule.value)
    return Array.isArray(parsed)
      ? parsed.filter((v): v is string => typeof v === 'string')
      : []
  } catch {
    return []
  }
}

/** The conditions with the one list condition on (field, operator)
 *  replaced by these picks, or dropped when there are none. */
export function withPicks(
  rules: ColumnFilter[],
  field: string,
  operator: string,
  picks: string[],
): ColumnFilter[] {
  const others = rules.filter(
    (r) => !(r.field === field && r.operator === operator),
  )
  return picks.length
    ? [...others, { field, operator, value: JSON.stringify(picks) }]
    : others
}

const regionNames =
  typeof Intl !== 'undefined' && 'DisplayNames' in Intl
    ? new Intl.DisplayNames(['en'], { type: 'region' })
    : null

function countryName(code: string): string {
  try {
    return regionNames?.of(code) ?? code
  } catch {
    return code
  }
}

/** A place pick ("remote", "US", "US/CA", "US/CA/San Francisco",
 *  "GB//London") as a person reads it. */
export function placeLabel(pick: string): string {
  if (pick === 'remote') return 'Remote'
  // A city keeps any slash of its own: only the first two separate levels.
  const [country, region = '', ...rest] = pick.split('/')
  const city = rest.join('/')
  if (city) return `${city}, ${region || countryName(country)}`
  if (region) return `${region}, ${countryName(country)}`
  return countryName(country)
}

export function operatorLabel(
  operator: string,
  kind: FilterField['kind'] | undefined,
): string {
  if (operator === 'gte') return kind === 'date' ? 'on or after' : 'at least'
  if (operator === 'lte') return kind === 'date' ? 'on or before' : 'at most'
  return operatorLabels[operator] ?? operator
}
