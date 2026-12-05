/**
 * The connection shape every list reads (job-scripts `api.connections`),
 * and the bridges that present a list the API still pages another way as
 * one. A plain module, so a route handler can bridge on the server and the
 * page only ever sees a connection: when the API converts an endpoint,
 * its route drops the bridge and no page changes.
 */

import { LEDGER_STEP } from './ledger-step'

/** The connection a list endpoint answers (job-scripts `api.connections`). */
export interface Connection<T> {
  nodes: T[]
  page_info: { end_cursor: string | null; has_next_page: boolean }
  /** Rows the whole query selects; a cursor never narrows it. */
  total_count?: number | null
}

/**
 * Bridges a list that still pages by number (`page`, `has_more`) into a
 * connection: the cursor is the next page's number. For endpoints not yet
 * converted to `api.connections`; delete the call when they are.
 */
export function pageNumberConnection<T>(
  nodes: T[],
  page: number,
  hasMore: boolean,
  total?: number | null,
): Connection<T> {
  return {
    nodes,
    page_info: {
      end_cursor: hasMore ? String(page + 1) : null,
      has_next_page: hasMore,
    },
    total_count: total,
  }
}

/** The page number a `pageNumberConnection` cursor names (1 before it). */
export function pageFromCursor(after: string | null | undefined): number {
  const page = Number(after)
  return Number.isInteger(page) && page >= 1 ? page : 1
}

/**
 * Bridges a list that still pages by offset (`limit`, `offset`,
 * `has_more`) into a connection: the cursor is the next offset. For
 * endpoints not yet converted; delete the call when they are.
 */
export function offsetConnection<T>(
  nodes: T[],
  offset: number,
  hasMore: boolean,
  total?: number | null,
): Connection<T> {
  return {
    nodes,
    page_info: {
      end_cursor: hasMore ? String(offset + nodes.length) : null,
      has_next_page: hasMore,
    },
    total_count: total,
  }
}

/** The offset an `offsetConnection` cursor names (0 before it). */
export function offsetFromCursor(after: string | null | undefined): number {
  const offset = Number(after)
  return Number.isInteger(offset) && offset >= 0 ? offset : 0
}

/**
 * How many nodes a list route asks the API for: the client's `first`
 * (the kit's ledger step), within what the endpoint allows.
 */
export function firstParam(params: URLSearchParams, maximum: number): number {
  const first = Number(params.get('first'))
  return Number.isInteger(first) && first >= 1
    ? Math.min(first, maximum)
    : Math.min(LEDGER_STEP, maximum)
}
