'use client'

import { Fragment, useCallback, useEffect, useRef, useState } from 'react'
import { ChevronRight } from 'lucide-react'
import {
  EmptyText,
  Ledger,
  LedgerHead,
  LoadState,
  Menu,
  TableSkeleton,
  Td,
  Th,
  ToolbarRow,
  Tr,
} from '@/app/admin/ui/kit'
import { fmtDateTime } from '@/app/admin/lib/format'
import { BASE_PATH } from '@/lib/base-path'

interface FailureRow {
  worker: string | null
  host: string
  check_type: string
  failures: number
  last_failure: string | null
}

interface FailureItem {
  worker?: string | null
  host?: string
  check_type?: string
  url?: string | null
  reason?: string | null
  error?: string | null
  created_at?: string | null
}

const WINDOWS = [
  { hours: 24, label: 'Last 24 hours' },
  { hours: 168, label: 'Last 7 days' },
  { hours: 720, label: 'Last 30 days' },
]

/** The worker-failures pivot, folded in as a tab with row drill-down. */
export function FailuresTab() {
  const [hours, setHours] = useState(24)
  const [rows, setRows] = useState<FailureRow[] | null>(null)
  const [failed, setFailed] = useState(false)
  const [openKey, setOpenKey] = useState<string | null>(null)
  const [items, setItems] = useState<FailureItem[] | null>(null)
  const [itemsFailed, setItemsFailed] = useState(false)
  // The drill whose response is still welcome; see the guard below.
  const drillKey = useRef<string | null>(null)

  useEffect(() => {
    // Window flips race; a slow earlier response must not land over the
    // window the control now shows.
    let cancelled = false
    setRows(null)
    setOpenKey(null)
    fetch(`${BASE_PATH}/admin/api/failures?hours=${hours}`, {
      cache: 'no-store',
    })
      .then((r) =>
        r.ok ? r.json() : Promise.reject(new Error(String(r.status))),
      )
      .then((d: { rows: FailureRow[] }) => {
        if (cancelled) return
        setRows(Array.isArray(d.rows) ? d.rows : [])
        setFailed(false)
      })
      .catch(() => {
        if (cancelled) return
        setRows([])
        setFailed(true)
      })
    return () => {
      cancelled = true
    }
  }, [hours])

  const drill = useCallback(
    (r: FailureRow) => {
      const key = `${r.worker ?? 'unknown'}|${r.host}|${r.check_type}`
      if (openKey === key) {
        setOpenKey(null)
        return
      }
      setOpenKey(key)
      setItems(null)
      setItemsFailed(false)
      drillKey.current = key
      const q = new URLSearchParams({ hours: String(hours), host: r.host })
      if (r.worker) q.set('worker', r.worker)
      fetch(`${BASE_PATH}/admin/api/failures?${q}`, { cache: 'no-store' })
        .then((res) =>
          res.ok ? res.json() : Promise.reject(new Error(String(res.status))),
        )
        .then((d: { items: FailureItem[] }) => {
          // Drilling a second row races the first drill's response; only
          // the row still open may fill the expansion.
          if (drillKey.current !== key) return
          setItems(Array.isArray(d.items) ? d.items : [])
        })
        .catch(() => {
          if (drillKey.current === key) setItemsFailed(true)
        })
    },
    [openKey, hours],
  )

  return (
    <>
      <ToolbarRow className="justify-between">
        <p className="text-xs text-[var(--x-slate)]">
          One worker failing on hosts the others handle fine usually means its
          IP is blocked there. Click a row for the individual failures.
        </p>
        <Menu
          required
          value={String(hours)}
          onChange={(v) => setHours(Number(v ?? '24'))}
          placeholder="Last 24 hours"
          label="Window"
          options={WINDOWS.map((w) => ({
            value: String(w.hours),
            label: w.label,
          }))}
        />
      </ToolbarRow>
      {failed && <LoadState state="error" noun="failures" />}
      {rows === null && !failed && <TableSkeleton rows={6} cols={5} />}
      {rows !== null && rows.length === 0 && !failed && (
        <EmptyText>
          No failures in this window. Pre-tracking rows count as
          &quot;unknown&quot;, so history builds from here.
        </EmptyText>
      )}
      {rows !== null && rows.length > 0 && (
        <Ledger minW={640}>
          <LedgerHead>
            <td className="w-8" />
            <Th>Worker</Th>
            <Th>Host</Th>
            <Th>Check</Th>
            <Th right>Failures</Th>
            <Th right>Last failure</Th>
          </LedgerHead>
          <tbody>
            {rows.map((r, i) => {
              const key = `${r.worker ?? 'unknown'}|${r.host}|${r.check_type}`
              const open = openKey === key
              return (
                <Fragment key={`${key}-${i}`}>
                  <Tr onOpen={() => drill(r)}>
                    <Td className="pl-3">
                      <ChevronRight
                        className={`h-3.5 w-3.5 text-[var(--x-ash)] transition-transform ${open ? 'rotate-90' : ''}`}
                        strokeWidth={1.5}
                      />
                    </Td>
                    <Td mono>{r.worker ?? 'unknown'}</Td>
                    <Td mono className="max-w-52 truncate" title={r.host}>
                      {r.host}
                    </Td>
                    <Td className="text-xs">{r.check_type}</Td>
                    <Td num>{r.failures}</Td>
                    <Td num nowrap className="text-xs text-[var(--x-slate)]">
                      {r.last_failure ? fmtDateTime(r.last_failure) : ''}
                    </Td>
                  </Tr>
                  {open && (
                    <tr className="border-b border-[var(--x-hair)] bg-[var(--x-wash)]/60">
                      <Td colSpan={6} className="px-6 py-3">
                        {itemsFailed && (
                          <LoadState state="error" noun="these failures" />
                        )}
                        {items === null && !itemsFailed && (
                          <p className="text-xs text-[var(--x-ash)]">
                            loading failures…
                          </p>
                        )}
                        {items !== null &&
                          items.length === 0 &&
                          !itemsFailed && (
                            <p className="text-xs text-[var(--x-ash)]">
                              No individual failures returned for this window.
                            </p>
                          )}
                        {items !== null && items.length > 0 && (
                          <ul className="space-y-2">
                            {items.slice(0, 20).map((it, j) => (
                              <li key={j} className="text-xs">
                                <span className="text-[var(--x-slate)] tabular-nums">
                                  {it.created_at
                                    ? fmtDateTime(it.created_at)
                                    : ''}
                                </span>{' '}
                                <span
                                  className="font-mono break-all text-[var(--x-ink)]"
                                  title={it.url ?? undefined}
                                >
                                  {it.url ?? it.host ?? ''}
                                </span>
                                {(it.reason || it.error) && (
                                  <span className="block pl-4 text-[var(--x-danger)]">
                                    {it.reason ?? it.error}
                                  </span>
                                )}
                              </li>
                            ))}
                            {items.length > 20 && (
                              <li className="text-xs text-[var(--x-ash)]">
                                …and {items.length - 20} more in this window
                              </li>
                            )}
                          </ul>
                        )}
                      </Td>
                    </tr>
                  )}
                </Fragment>
              )
            })}
          </tbody>
        </Ledger>
      )}
    </>
  )
}
