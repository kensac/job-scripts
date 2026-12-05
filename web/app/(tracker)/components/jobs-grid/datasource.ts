import type { IGetRowsParams } from 'ag-grid-community'
import type { JobsQuery } from '@/lib/jobs/tracker/client'
import type { ColumnFilter } from '@/lib/jobs/tracker/column-filters'
import { TrackerApiError } from '@/lib/jobs/tracker/types'

export type SortKey = { key: string; dir: 'asc' | 'desc' }

/** The toolbar's filters, as the datasource reads and the board saves them. */
export interface BoardFilters {
  columnFilters: ColumnFilter[]
  statuses: string[]
  source: string
  ats: string
  showHidden: boolean
  search: string
}

export const NO_FILTERS: BoardFilters = {
  columnFilters: [],
  statuses: [],
  source: '',
  ats: '',
  showHidden: false,
  search: '',
}

/**
 * The read for one grid window. `key` names the dataset by its order, so
 * the window requests retire a read made under an older one; `query` is the
 * /user/jobs request. The stack, when set, wins over the header sort.
 */
export function windowRequest(
  p: IGetRowsParams,
  f: BoardFilters,
  stack: SortKey[],
  withTotal: boolean,
): { key: string; query: JobsQuery } {
  const sm0 = p.sortModel[0]
  const sm =
    sm0?.colId === 'waiting'
      ? {
          colId: 'date_applied',
          sort: sm0.sort === 'desc' ? 'asc' : 'desc',
        }
      : sm0
  return {
    key: JSON.stringify({ sort: stack.length ? stack : sm }),
    query: {
      // Nobody has sorted: send no sort at all and let the server apply
      // the configured default (board_default_sort, date_posted then
      // added_at). A literal here was a second opinion that always won,
      // because the client always sent one, so the server default could
      // never apply and the two could disagree without anyone noticing.
      sort: stack.length > 0 ? stack.map((x) => x.key).join(',') : sm?.colId,
      dir:
        stack.length > 0
          ? stack.map((x) => x.dir).join(',')
          : (sm?.sort as 'asc' | 'desc' | undefined),
      offset: p.startRow,
      limit: Math.max(1, p.endRow - p.startRow),
      with_total: withTotal,
      // The ATS counts move with every other filter, so they are
      // re-read with the first block of every dataset.
      with_facets: p.startRow === 0,
      statuses: f.statuses.map((x) => (x === '' ? 'not_applied' : x)),
      search: f.search || undefined,
      source: f.source || undefined,
      ats: f.ats || undefined,
      include_hidden: f.showHidden,
      column_filters: f.columnFilters,
    },
  }
}

/** What a failed window read says, beyond the generic sentence. */
export function windowErrorDetail(error: unknown): string | null {
  if (!(error instanceof TrackerApiError)) return null
  if (error.code === 'API_TOO_OLD')
    return 'The server needs an update to apply these filters. Your filters have not been discarded.'
  if (error.status === 422)
    return 'A filter is not supported or has an invalid value. Review your conditions and apply them again.'
  return null
}
