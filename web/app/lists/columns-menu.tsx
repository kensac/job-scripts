'use client'

import { ArrowDown, ArrowUp, Columns3 } from 'lucide-react'
import { Btn, CheckRow, Popover } from '@/app/admin/ui/kit'
import { COLUMNS, type ColumnKey } from './job-rows'
import type { ColumnPrefs } from './columns'

/**
 * Show, hide and reorder columns.
 *
 * Reordering is two buttons rather than a drag. A drag is what the
 * internal board gives, because AG Grid gives it for free; built by hand
 * it is the one gesture that works with a mouse and with nothing else,
 * and a public board is the surface most likely to be read on a phone or
 * by keyboard. Up and down work everywhere.
 */
export function ColumnsMenu({
  prefs,
  available,
  onToggle,
  onMove,
  onReset,
}: {
  prefs: ColumnPrefs
  /** Columns this deployment can actually fill. */
  available: Set<ColumnKey>
  onToggle: (key: ColumnKey) => void
  onMove: (key: ColumnKey, by: -1 | 1) => void
  onReset: () => void
}) {
  const ordered = prefs.order.filter((k) => available.has(k))
  const hiddenCount = ordered.filter((k) => prefs.hidden.includes(k)).length
  const name = (k: ColumnKey) => COLUMNS.find((c) => c.key === k)?.name ?? k

  return (
    <Popover
      label={
        <span className="flex items-center gap-1.5">
          <Columns3 className="h-3.5 w-3.5 shrink-0" strokeWidth={1.5} />
          Columns
          {hiddenCount > 0 && (
            <span className="text-[var(--x-ash)] tabular-nums">
              {ordered.length - hiddenCount}/{ordered.length}
            </span>
          )}
        </span>
      }
    >
      {() => (
        <div className="min-w-56">
          {ordered.map((key, i) => (
            <div key={key} className="flex items-center gap-1">
              <CheckRow
                className="min-w-0 flex-1"
                checked={!prefs.hidden.includes(key)}
                onChange={() => onToggle(key)}
              >
                <span className="truncate">{name(key)}</span>
              </CheckRow>
              <button
                type="button"
                aria-label={`Move ${name(key)} earlier`}
                disabled={i === 0}
                onClick={() => onMove(key, -1)}
                className="flex h-6 w-6 shrink-0 cursor-pointer items-center justify-center rounded text-[var(--x-ash)] hover:bg-[var(--x-wash)] hover:text-[var(--x-ink)] disabled:cursor-not-allowed disabled:opacity-30"
              >
                <ArrowUp className="h-3.5 w-3.5" strokeWidth={1.5} />
              </button>
              <button
                type="button"
                aria-label={`Move ${name(key)} later`}
                disabled={i === ordered.length - 1}
                onClick={() => onMove(key, 1)}
                className="flex h-6 w-6 shrink-0 cursor-pointer items-center justify-center rounded text-[var(--x-ash)] hover:bg-[var(--x-wash)] hover:text-[var(--x-ink)] disabled:cursor-not-allowed disabled:opacity-30"
              >
                <ArrowDown className="h-3.5 w-3.5" strokeWidth={1.5} />
              </button>
            </div>
          ))}
          <div className="mt-1 border-t border-[var(--x-hair)] pt-1">
            <Btn size="sm" variant="ghost" onClick={onReset}>
              Reset layout
            </Btn>
          </div>
        </div>
      )}
    </Popover>
  )
}
