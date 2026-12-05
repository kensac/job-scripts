import { useEffect, useState } from 'react'
import {
  Drawer,
  EmptyText,
  Hint,
  Ledger,
  LedgerHead,
  LoadState,
  RowChevron,
  SectionLabel,
  TableSkeleton,
  Td,
  Th,
  Tr,
} from '@/app/admin/ui/kit'
import { fmtDateTime, fmtInt } from '@/app/admin/lib/format'
import {
  getApplyProblemReport,
  listApplyReports,
} from '@/lib/jobs/tracker/client'
import type {
  ApplyProblemReport,
  ApplyProblemReportDetail,
} from '@/lib/jobs/tracker/types'
import { isMissing } from './is-missing'

export function ProblemReportsTab({
  selected,
  onSelect,
}: {
  selected: string | null
  onSelect: (id: string | null) => void
}) {
  const [rows, setRows] = useState<ApplyProblemReport[] | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )
  const [detail, setDetail] = useState<ApplyProblemReportDetail | null>(null)
  const [detailState, setDetailState] = useState<'idle' | 'loading' | 'error'>(
    'idle',
  )
  useEffect(() => {
    listApplyReports(200)
      .then((r) => {
        setRows(r)
        setState('ok')
      })
      .catch((e: unknown) => setState(isMissing(e) ? 'missing' : 'error'))
  }, [])
  useEffect(() => {
    if (!selected) {
      setDetail(null)
      setDetailState('idle')
      return
    }
    let stale = false
    setDetailState('loading')
    getApplyProblemReport(selected)
      .then((d) => {
        if (stale) return
        setDetail(d)
        setDetailState('idle')
      })
      .catch(() => {
        if (!stale) setDetailState('error')
      })
    return () => {
      stale = true
    }
  }, [selected])

  if (state === 'loading') return <TableSkeleton rows={6} />
  if (state === 'missing')
    return <LoadState state="missing" noun="problem reports" />
  if (state === 'error' || !rows)
    return <LoadState state="error" noun="problem reports" />

  const fields = detail?.page?.fields ?? []
  // resolved and filled sit beside the fields in the capture, keyed by the
  // field's key, so the row has to look them up rather than read them off f.
  const resolved = new Map(
    (detail?.page?.resolved?.fields ?? []).map((e) => [
      cellText(e.key),
      e.value,
    ]),
  )
  const filled = detail?.page?.filled ?? {}
  return (
    <div className="space-y-4">
      <p className="text-xs text-[var(--x-slate)]">
        Forms you reported from the extension because they would not fill, with
        the page as captured. Each is a host or a control the filler does not
        read yet.
      </p>
      {rows.length === 0 ? (
        <EmptyText>No problem reported yet.</EmptyText>
      ) : (
        <Ledger minW={820}>
          <LedgerHead>
            <Th>Page</Th>
            <Th>Host</Th>
            <Th>Note</Th>
            <Th right>Fields</Th>
            <Th right>Reported</Th>
            <td className="w-8" />
          </LedgerHead>
          <tbody>
            {rows.map((r) => (
              // A report is an ENTITY, so the row OPENS it (DESIGN.md's
              // gesture map), and the record reads in a drawer beside the
              // list. An in-place expand would render below the whole
              // table, so clicking a row would appear to do nothing.
              <Tr
                key={r.id}
                onOpen={() => onSelect(String(r.id))}
                label={`Open report ${r.id}`}
              >
                {/* Sentences in a cell WRAP and clamp (DESIGN.md); they do
                    not truncate behind a hover affordance that says the
                    same thing the cell already says. */}
                <Td className="max-w-[28rem] py-2 text-sm text-[var(--x-ink)]">
                  <span className="line-clamp-2">
                    {r.title || r.url.replace(/^https?:\/\//, '')}
                  </span>
                </Td>
                <Td mono className="text-xs text-[var(--x-slate)]">
                  {r.host ?? ''}
                </Td>
                <Td className="max-w-[22rem] py-2 text-xs text-[var(--x-slate)]">
                  {r.note && <span className="line-clamp-2">{r.note}</span>}
                </Td>
                <Td num className="text-xs">
                  {fmtInt(r.fields)}
                </Td>
                <Td num nowrap className="text-xs text-[var(--x-slate)]">
                  {fmtDateTime(r.created_at)}
                </Td>
                <RowChevron />
              </Tr>
            ))}
          </tbody>
        </Ledger>
      )}

      <Drawer
        open={selected !== null}
        onClose={() => onSelect(null)}
        title={
          <div className="text-sm text-[var(--x-ink)]">
            {detail
              ? `Report ${detail.id}: ${detail.page?.title || detail.host || detail.url}`
              : 'Report'}
          </div>
        }
      >
        {selected !== null && detailState === 'loading' && (
          <TableSkeleton rows={6} cols={3} />
        )}
        {selected !== null && detailState === 'error' && (
          <LoadState state="error" noun="this report" />
        )}
        {detail && (
          <div className="space-y-3">
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <h2 className="text-sm text-[var(--x-ink)]">
                Report {detail.id}:{' '}
                {detail.page?.title || detail.host || detail.url}
              </h2>
              <a
                href={detail.url}
                target="_blank"
                rel="noopener noreferrer"
                className="text-xs text-[var(--x-slate)] underline decoration-[var(--x-smoke)] decoration-dotted underline-offset-[3px] hover:decoration-solid"
              >
                open the form
              </a>
              <span className="text-xs text-[var(--x-slate)]">
                {fmtDateTime(detail.created_at)}
              </span>
            </div>
            {detail.note && (
              <p className="text-xs whitespace-pre-wrap text-[var(--x-ink)]">
                {detail.note}
              </p>
            )}
            {fields.length === 0 ? (
              <p className="text-xs text-[var(--x-ash)]">
                The capture holds no fields.
              </p>
            ) : (
              <Ledger minW={900}>
                <LedgerHead>
                  <Th>Label</Th>
                  <Th>Kind</Th>
                  <Th>Control</Th>
                  <Th>Options</Th>
                  <Th>Current</Th>
                  <Th>Resolved</Th>
                  <Th>Filled</Th>
                </LedgerHead>
                <tbody>
                  {fields.map((f, i) => {
                    const options = Array.isArray(f.options) ? f.options : []
                    const key = cellText(f.key)
                    const took = filled[key]
                    const optionsAll = options.map(cellText).join(' | ')
                    const optionsShown =
                      options.slice(0, 6).map(cellText).join(' | ') +
                      (options.length > 6 ? ` … +${options.length - 6}` : '')
                    const currentText = cellText(f.current)
                    const resolvedText = cellText(resolved.get(key))
                    const filledText =
                      (took && took.ok === false ? '(not taken) ' : '') +
                      cellText(took?.value)
                    return (
                      <tr key={i}>
                        <Td className="text-sm text-[var(--x-ink)]">
                          {cellText(f.label)}
                        </Td>
                        <Td className="text-xs">{cellText(f.kind)}</Td>
                        <Td mono className="text-xs text-[var(--x-slate)]">
                          {cellText(f.control)}
                        </Td>
                        {/* A title duplicating what the cell already
                            shows is noise; Hint earns its place only
                            when the full list runs longer than the
                            truncated/summarised text on screen. */}
                        <Td className="max-w-[18rem] truncate text-xs text-[var(--x-slate)]">
                          {optionsShown &&
                            (optionsAll.length > optionsShown.length ? (
                              <Hint text={optionsAll}>{optionsShown}</Hint>
                            ) : (
                              optionsShown
                            ))}
                        </Td>
                        <Td className="max-w-[12rem] truncate text-xs">
                          <ClippedText text={currentText} />
                        </Td>
                        <Td className="max-w-[12rem] truncate text-xs">
                          <ClippedText text={resolvedText} />
                        </Td>
                        <Td className="max-w-[12rem] truncate text-xs">
                          <ClippedText text={filledText} />
                        </Td>
                      </tr>
                    )
                  })}
                </tbody>
              </Ledger>
            )}
            {detail.page?.html && (
              <div>
                <SectionLabel>
                  Captured page (
                  {fmtInt(Math.round(detail.page.html.length / 1024))} KB)
                </SectionLabel>
                {/* A scroll box, not a disclosure. Long text does not need
                  permission to exist: it needs somewhere bounded to sit
                  and a handle to make that bigger. `resize-y` is the
                  browser's own, which costs nothing and behaves the way
                  every textarea already does. */}
                <pre
                  tabIndex={0}
                  className="mt-1 h-64 resize-y overflow-auto rounded border border-[var(--x-hair)] bg-[var(--x-wash)] p-3 text-[11px] break-all whitespace-pre-wrap text-[var(--x-slate)]"
                >
                  {detail.page.html}
                </pre>
              </div>
            )}
          </div>
        )}
      </Drawer>
    </div>
  )
}

function cellText(v: unknown): string {
  if (v === null || v === undefined) return ''
  if (typeof v === 'string') return v
  if (typeof v === 'object') return JSON.stringify(v)
  return String(v)
}

/** A cell that truncates past 24 characters keeps the whole text on a
 *  Hint; shorter text shows as is. */
function ClippedText({ text }: { text: string }) {
  return text.length > 24 ? <Hint text={text}>{text}</Hint> : text
}
