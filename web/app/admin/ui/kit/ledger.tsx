'use client'

/**
 * Tables: the ledger, its rows, cells and headers, and client-side
 * sorting. Lists that grow read through `./connection.tsx`.
 */

import { Children, type ReactNode } from 'react'
import { ChevronDown, ChevronRight } from 'lucide-react'
import { cn } from '@/lib/utils'
import { labelType } from './controls'
import { Skeleton } from './content'

/**
 * The one way to put a table on a page: scroll container + full-width
 * table, with the minimum width the content actually needs (the 42-table
 * census found nine different treatments of exactly this boilerplate).
 * Rows are h-11 by convention; cells come from Td.
 *
 * `stack` is for a ledger whose rows carry the page's action. Below sm the
 * header drops and each row reads top to bottom as one block, so the
 * buttons sit under the text instead of a screen-width to the right
 * (the inbox's Decide column started about 600px off a 390px screen).
 * Only for rows that read without their column labels.
 */
export function Ledger({
  minW,
  stack,
  busy,
  children,
  className,
}: {
  /** Content's real minimum width in px; omit for narrow tables. */
  minW?: number
  /** Below sm, stack each row's cells instead of panning sideways. */
  stack?: boolean
  /**
   * The rows on screen are being replaced (a new filter's first page is on
   * its way; `useConnection`'s `switching`). They stay, dimmed, so the
   * table keeps its height instead of collapsing to a skeleton.
   */
  busy?: boolean
  children: ReactNode
  className?: string
}) {
  return (
    <div className="overflow-x-auto">
      <table
        aria-busy={busy || undefined}
        className={cn(
          'w-full text-sm transition-opacity duration-200',
          busy && 'opacity-60',
          stack &&
            // The row's chevron moves to its top-right corner, and the
            // empty spacer cell a row without one carries is dropped. A
            // block row drops Tr's h-11 too: as a block it is a fixed
            // height, and the stacked cells overflowed into the next row.
            'max-sm:block max-sm:[&_[data-row-chevron]]:absolute max-sm:[&_[data-row-chevron]]:top-3 max-sm:[&_[data-row-chevron]]:right-0 max-sm:[&_tbody]:block max-sm:[&_td]:block max-sm:[&_td]:py-0.5 max-sm:[&_td:empty]:hidden max-sm:[&_thead]:hidden max-sm:[&_tr]:relative max-sm:[&_tr]:block max-sm:[&_tr]:h-auto max-sm:[&_tr]:py-2',
          stack && minW && 'sm:min-w-(--ledger-min-w)',
          className,
        )}
        style={
          !minW
            ? undefined
            : stack
              ? ({ '--ledger-min-w': `${minW}px` } as React.CSSProperties)
              : { minWidth: minW }
        }
      >
        {children}
      </table>
    </div>
  )
}

/** The canonical header row (every table in the census had converged on
 *  this one style; now it has a name). */
export function LedgerHead({ children }: { children: ReactNode }) {
  return (
    <thead>
      <tr className="border-b border-[var(--x-hair)]">{children}</tr>
    </thead>
  )
}

/**
 * A ledger row. Twenty-eight of them were hand-typed across seven
 * spellings of the same class string, and the eleven that OPEN something
 * were `<tr onClick>` with no tabIndex, no role and no key handler: every
 * drawer in both apps was mouse-only, which is WCAG 2.1.1 and the
 * keyboard half of heuristic 7 (flexibility and efficiency of use).
 *
 * Pass `onOpen` and the row becomes a real control - focusable, Enter and
 * Space open it, the focus ring lands on it - and gets `group` so
 * `RowChevron` and the hover wash work. `label` names it for a screen
 * reader ("Open greenhouse-io"); without one the row is still reachable,
 * it just announces its own text.
 */
export function Tr({
  onOpen,
  label,
  dense,
  className,
  children,
  ...props
}: React.ComponentProps<'tr'> & {
  /** Makes the row the thing that opens the record. */
  onOpen?: () => void
  /** Accessible name for the open action. */
  label?: string
  /** h-10 instead of h-11, for dense sub-tables. */
  dense?: boolean
}) {
  return (
    <tr
      className={cn(
        dense ? 'h-10' : 'h-11',
        'border-b border-[var(--x-hair)] last:border-0',
        onOpen &&
          'group cursor-pointer hover:bg-[var(--x-wash)] focus-visible:bg-[var(--x-wash)]',
        className,
      )}
      {...(onOpen
        ? {
            // No role="button": on a <tr> it strips the row out of the
            // table (its cells stop being cells to a screen reader) and
            // every control inside becomes a button nested in a button.
            // A focusable, named row keeps both.
            tabIndex: 0,
            'aria-label': label,
            onClick: onOpen,
            onKeyDown: (e: React.KeyboardEvent<HTMLTableRowElement>) => {
              if (e.key !== 'Enter' && e.key !== ' ') return
              // Only the row's own key press: a control inside it (a
              // Menu, a ConfirmBtn) handles its own keys.
              if (e.target !== e.currentTarget) return
              e.preventDefault()
              onOpen()
            },
          }
        : {})}
      {...props}
    >
      {children}
    </tr>
  )
}

/**
 * Header cell; pass `sortKey` + `sort` + `onSort` to make the column
 * sortable. The affordance stays quiet: the chevron shows only on the
 * active column (flipped for ascending) and reveals on hover elsewhere.
 * Numeric columns usually want `defaultDir="desc"` (big things first).
 */
export function Th({
  className,
  right,
  children,
  sortKey,
  sort,
  onSort,
  defaultDir = 'asc',
  ...rest
}: React.ComponentProps<'th'> & {
  right?: boolean
  sortKey?: string
  sort?: SortState | null
  onSort?: (next: SortState) => void
  defaultDir?: SortDir
}) {
  const base = cn('px-4 py-2.5', labelType)
  const sortable = sortKey !== undefined && onSort !== undefined
  if (!sortable) {
    // A column with no heading (a chevron, a row action) is a <td>: an
    // empty <th> is announced as a header with no name.
    const Cell = Children.toArray(children).length === 0 ? 'td' : 'th'
    return (
      <Cell
        className={cn(base, right ? 'text-right' : 'text-left', className)}
        {...rest}
      >
        {children}
      </Cell>
    )
  }
  const active = sort?.key === sortKey
  return (
    <th
      className={cn(base, right ? 'text-right' : 'text-left', className)}
      aria-sort={
        active ? (sort.dir === 'asc' ? 'ascending' : 'descending') : undefined
      }
      // Header cells carry drag handlers on the public board, so `Th`
      // passes the rest of its props on rather than swallowing them; it
      // was the same shape as the aria-label bug the forwarding test was
      // written for.
      {...rest}
    >
      <button
        type="button"
        onClick={() =>
          onSort(
            active
              ? { key: sortKey, dir: sort.dir === 'asc' ? 'desc' : 'asc' }
              : { key: sortKey, dir: defaultDir },
          )
        }
        className={cn(
          'group inline-flex cursor-pointer items-center gap-0.5 tracking-[0.04em] uppercase transition-colors hover:text-[var(--x-ink)]',
          right && 'flex-row-reverse',
        )}
      >
        {children}
        <ChevronDown
          className={cn(
            'h-3 w-3 shrink-0 transition-opacity',
            active
              ? cn('opacity-100', sort.dir === 'asc' && 'rotate-180')
              : 'opacity-35 group-hover:opacity-70',
          )}
          strokeWidth={1.5}
        />
      </button>
    </th>
  )
}

/**
 * The two cell recipes the census found copied 30 and 23 times under
 * slightly different class strings: `num` right-aligns with tabular
 * numerals, `muted` drops to the small slate voice, `mono` for ids,
 * `nowrap` for cells that should widen their (scrollable) table rather
 * than wrap. Compose; pass className for the rest.
 */
export function Td({
  num,
  muted,
  mono,
  nowrap,
  className,
  children,
  ...props
}: React.ComponentProps<'td'> & {
  num?: boolean
  muted?: boolean
  mono?: boolean
  nowrap?: boolean
}) {
  return (
    <td
      className={cn(
        'px-4',
        num && 'text-right tabular-nums',
        muted && 'text-xs text-[var(--x-slate)]',
        mono && 'font-mono text-xs',
        nowrap && 'whitespace-nowrap',
        className,
      )}
      {...props}
    >
      {children}
    </td>
  )
}

export function RowChevron() {
  return (
    // align-middle on the cell itself: rows with stacked lines are
    // align-top, and a chevron pinned to the first line read as misaligned.
    <td data-row-chevron className="w-8 pr-3 text-right align-middle">
      <ChevronRight
        className="ml-auto h-3.5 w-3.5 text-[var(--x-ash)] opacity-60 transition-opacity group-hover:opacity-100"
        strokeWidth={1.5}
      />
    </td>
  )
}

export type SortDir = 'asc' | 'desc'

export interface SortState {
  key: string
  dir: SortDir
}

/**
 * Generic client-side sort for a loaded table. Nulls sort last in either
 * direction; numbers compare numerically, everything else as strings. Use
 * only when the whole result set is already on the client - a server-sorted
 * endpoint (sort=/dir= params) must be driven instead, so sorting covers
 * every row rather than the loaded slice.
 */
export function sortRows<T>(
  rows: T[],
  sort: SortState | null,
  get: (row: T, key: string) => unknown,
): T[] {
  if (!sort) return rows
  const dir = sort.dir === 'asc' ? 1 : -1
  return [...rows].sort((a, b) => {
    const av = get(a, sort.key)
    const bv = get(b, sort.key)
    if (av == null && bv == null) return 0
    if (av == null) return 1
    if (bv == null) return -1
    if (typeof av === 'number' && typeof bv === 'number') {
      return (av - bv) * dir
    }
    return String(av).localeCompare(String(bv)) * dir
  })
}

/** Bone footer strip: bulk-select left, range/status right. */
/**
 * The bar under a table: counts on the left, verbs on the right. It sticks
 * to the bottom of the viewport, because the table above it grows as it is
 * scrolled and a bar left in the flow after it could never be reached.
 */
export function FooterBar({
  left,
  right,
}: {
  left?: ReactNode
  right?: ReactNode
}) {
  return (
    // flex-wrap: footers carry sentences plus verbs now (bulk bars, the
    // filtered cancel), and two slots that cannot wrap past each other
    // were the page's only sideways overflow at 390.
    <div className="sticky bottom-0 z-10 flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5 rounded-b-lg border-t border-[var(--x-hair)] bg-[var(--x-wash)] px-3 py-1.5 text-xs text-[var(--x-slate)]">
      <div className="min-w-0">{left}</div>
      <div className="shrink-0 tabular-nums">{right}</div>
    </div>
  )
}

/**
 * Anything that has to come after a list that grows as it is scrolled (a
 * bulk-action bar, the confirmation it opens): pinned to the bottom of the
 * viewport so it stays reachable however much of the list has loaded.
 * Everything else that explains or acts on a list belongs above it.
 */
export function ListTail({ children }: { children: ReactNode }) {
  return (
    <div className="sticky bottom-0 z-10 bg-[var(--x-card)]">{children}</div>
  )
}

export function TableSkeleton({
  rows = 8,
  cols = 5,
}: {
  rows?: number
  cols?: number
}) {
  return (
    <div>
      {Array.from({ length: rows }).map((_, r) => (
        <div
          key={r}
          // h-11 is Tr's default row; at h-10 every loaded table grew 4px a row.
          className="flex h-11 items-center gap-4 border-b border-[var(--x-hair)] px-4 last:border-0"
        >
          {Array.from({ length: cols }).map((_, c) => (
            <Skeleton
              key={c}
              className={cn(
                'h-3',
                c === 0 ? 'w-24' : c === 1 ? 'w-40' : 'w-16',
              )}
            />
          ))}
        </div>
      ))}
    </div>
  )
}
