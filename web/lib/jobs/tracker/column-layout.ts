type SortedColumn = { sort?: string | null; sortIndex?: number | null }

/**
 * A saved column layout with at most one header sort. The board's header
 * carries one key, because the datasource sends only the first; a longer
 * order lives in the Sort by stack. Layouts saved while the header still
 * took shift-click hold two, which drew truncated "DATE A… 1" and
 * "DATE AP… 2" headers for an order the server never applied. Keeps the
 * first, which is the one the board was really sorted by.
 */
export function oneHeaderSort<T extends SortedColumn>(state: T[]): T[] {
  const first = state
    .filter((c) => c.sort)
    .sort((a, b) => (a.sortIndex ?? 0) - (b.sortIndex ?? 0))[0]
  return state.map((c) =>
    c === first || !c.sort ? c : { ...c, sort: null, sortIndex: null },
  )
}
