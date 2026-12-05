'use client'

import { useCallback, useRef, useState, type RefObject } from 'react'
import type { GridApi } from 'ag-grid-community'
import { Columns3, HelpCircle, Pin, RotateCcw } from 'lucide-react'
import useClickOutside from '@/hooks/useClickOutside'
import { Btn, CheckRow } from '@/app/admin/ui/kit'
import type { JobRow } from '@/lib/jobs/tracker/types'
import type { ColumnEntry } from './columns'

const POPOVER =
  'absolute z-40 mt-1 rounded-md border border-[var(--x-hair)] bg-[var(--x-card)] p-2'

/**
 * The Columns popover: hide, show, pin and reset the board's columns.
 * Community AG Grid has no built-in hide/pin menu.
 */
export function ColumnsMenu({
  gridApiRef,
  columnCatalog,
  resetColumns,
}: {
  gridApiRef: RefObject<GridApi<JobRow> | null>
  columnCatalog: ColumnEntry[]
  resetColumns: () => void
}) {
  const [columnsOpen, setColumnsOpen] = useState(false)
  const [colState, setColState] = useState<
    Record<string, { hidden: boolean; pinned: 'left' | 'right' | null }>
  >({})
  const columnsRef = useRef<HTMLDivElement>(null)
  useClickOutside(columnsRef as RefObject<HTMLDivElement>, () =>
    setColumnsOpen(false),
  )

  const syncColState = useCallback(() => {
    const api = gridApiRef.current
    if (!api) return
    const next: Record<
      string,
      { hidden: boolean; pinned: 'left' | 'right' | null }
    > = {}
    for (const c of api.getColumnState()) {
      next[c.colId] = {
        hidden: Boolean(c.hide),
        pinned: c.pinned === 'left' || c.pinned === 'right' ? c.pinned : null,
      }
    }
    setColState(next)
  }, [gridApiRef])

  const toggleColumn = useCallback(
    (id: string, visible: boolean) => {
      // onColumnVisible fires persistLayout, so the choice saves itself.
      gridApiRef.current?.setColumnsVisible([id], visible)
      syncColState()
    },
    [gridApiRef, syncColState],
  )

  const pinColumn = useCallback(
    (id: string, pinned: 'left' | 'right' | null) => {
      gridApiRef.current?.applyColumnState({
        state: [{ colId: id, pinned }],
      })
      syncColState()
    },
    [gridApiRef, syncColState],
  )

  return (
    <div ref={columnsRef} className="relative">
      <Btn
        variant="outline"
        onClick={() => {
          syncColState()
          setColumnsOpen((v) => !v)
        }}
      >
        <Columns3 className="h-3.5 w-3.5" strokeWidth={1.5} /> Columns
      </Btn>
      {columnsOpen && (
        <div className={`${POPOVER} right-0 w-80`}>
          <div className="flex items-center justify-between px-1.5 pb-1.5">
            <p className="text-xs text-[var(--x-ash)]">
              Untick to hide; the pin keeps a column in view. Saved
              automatically.
            </p>
            <button
              type="button"
              title="Reset columns to the default layout"
              className="text-xs whitespace-nowrap text-[var(--x-slate)] hover:text-[var(--x-ink)]"
              onClick={resetColumns}
            >
              <RotateCcw className="mr-0.5 inline h-3 w-3" strokeWidth={1.5} />
              Reset
            </button>
          </div>
          <ul className="max-h-80 space-y-1 overflow-y-auto">
            {columnCatalog.map((c) => {
              const st = colState[c.id]
              const pinned = st?.pinned ?? null
              return (
                <li
                  key={c.id}
                  className="flex items-center gap-2 rounded px-1.5 py-1 hover:bg-[var(--x-wash)]"
                >
                  <CheckRow
                    className="min-w-0 flex-1 px-0 py-0 hover:bg-transparent"
                    checked={!(st?.hidden ?? false)}
                    onChange={(on) => toggleColumn(c.id, on)}
                  >
                    <span className="min-w-0 flex-1">
                      <span className="block text-sm text-[var(--x-ink)]">
                        {c.label}
                      </span>
                      <span className="block truncate text-xs text-[var(--x-ash)]">
                        {c.hint}
                      </span>
                    </span>
                  </CheckRow>
                  <button
                    type="button"
                    title={
                      pinned
                        ? 'Unpin this column'
                        : 'Pin this column to the left edge'
                    }
                    aria-label={`${pinned ? 'Unpin' : 'Pin'} ${c.label}`}
                    className={
                      pinned
                        ? 'text-[var(--x-accent)]'
                        : 'text-[var(--x-smoke)] hover:text-[var(--x-slate)]'
                    }
                    onClick={() => pinColumn(c.id, pinned ? null : 'left')}
                  >
                    <Pin className="h-3.5 w-3.5" strokeWidth={1.5} />
                  </button>
                </li>
              )
            })}
          </ul>
        </div>
      )}
    </div>
  )
}

/** The footer's "How this board works" popover. */
export function BoardHelp() {
  const [helpOpen, setHelpOpen] = useState(false)
  const helpRef = useRef<HTMLDivElement>(null)
  useClickOutside(helpRef as RefObject<HTMLDivElement>, () =>
    setHelpOpen(false),
  )
  return (
    <div ref={helpRef} className="relative">
      <button
        type="button"
        aria-label="Board shortcuts and help"
        className="flex items-center gap-1 text-xs text-[var(--x-slate)] hover:text-[var(--x-ink)]"
        onClick={() => setHelpOpen((v) => !v)}
      >
        <HelpCircle className="h-3.5 w-3.5" strokeWidth={1.5} /> How this board
        works
      </button>
      {helpOpen && (
        <div className={`${POPOVER} bottom-full left-0 mb-1 w-80`}>
          <ul className="space-y-2 p-1 text-xs text-[var(--x-slate)]">
            <li>
              Click a cell once to edit it; the status tag opens its list
              directly. Setting a status on an undated row stamps today&apos;s
              date for you.
            </li>
            <li>
              Click a company to open the job&apos;s full detail, or press Enter
              on any cell that does not edit.
            </li>
            <li>
              Click a row to select it, shift-click for a range, cmd/ctrl-click
              to toggle one. Actions for the selection appear above the table.
            </li>
            <li>
              Drag column headers to reorder, drag edges to resize, and use
              Columns to hide, show, pin, or reset. Your arrangement saves to
              your account automatically.
            </li>
            <li>
              Hover a row for the flag, which reports bad data to the
              maintainer.
            </li>
          </ul>
        </div>
      )}
    </div>
  )
}
