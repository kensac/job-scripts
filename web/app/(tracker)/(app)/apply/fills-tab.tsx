import { useEffect, useState } from 'react'
import {
  EmptyText,
  Ledger,
  LedgerHead,
  LoadState,
  TableSkeleton,
  Tag,
  Td,
  Th,
} from '@/app/admin/ui/kit'
import { fmtDateTime, fmtInt } from '@/app/admin/lib/format'
import { listFills } from '@/lib/jobs/tracker/client'
import type { ApplyFill } from '@/lib/jobs/tracker/types'
import { isMissing } from './is-missing'

export function FillsTab() {
  const [rows, setRows] = useState<ApplyFill[] | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )
  useEffect(() => {
    listFills(200)
      .then((r) => {
        setRows(r)
        setState('ok')
      })
      .catch((e: unknown) => setState(isMissing(e) ? 'missing' : 'error'))
  }, [])
  if (state === 'loading') return <TableSkeleton rows={6} />
  if (state === 'missing') return <LoadState state="missing" noun="fills" />
  if (state === 'error' || !rows)
    return <LoadState state="error" noun="fills" />
  if (rows.length === 0) return <EmptyText>No form filled yet.</EmptyText>
  return (
    <Ledger minW={820}>
      <LedgerHead>
        <Th>Posting</Th>
        <Th>Host</Th>
        <Th right>Fields</Th>
        <Th>Outcome</Th>
        <Th right>Filled</Th>
        <Th right>Submitted</Th>
      </LedgerHead>
      <tbody>
        {rows.map((f) => (
          <tr key={f.id}>
            <Td className="text-sm">
              <a
                href={f.url}
                target="_blank"
                rel="noopener noreferrer"
                className="text-[var(--x-ink)] underline decoration-[var(--x-smoke)] decoration-dotted underline-offset-[3px] hover:decoration-solid"
              >
                {f.company || f.title
                  ? `${f.company ?? ''}${f.company && f.title ? ' · ' : ''}${f.title ?? ''}`
                  : f.url.replace(/^https?:\/\//, '').slice(0, 80)}
              </a>
            </Td>
            <Td mono className="text-xs text-[var(--x-slate)]">
              {f.host ?? ''}
            </Td>
            <Td num className="text-xs">
              {fmtInt(f.fields)}
            </Td>
            <Td>
              <Tag tone={f.submitted_at ? 'good' : 'quiet'}>
                {f.submitted_at ? 'submitted' : 'filled, not submitted'}
              </Tag>
            </Td>
            <Td num nowrap className="text-xs text-[var(--x-slate)]">
              {fmtDateTime(f.created_at)}
            </Td>
            <Td num nowrap className="text-xs text-[var(--x-slate)]">
              {f.submitted_at ? fmtDateTime(f.submitted_at) : ''}
            </Td>
          </tr>
        ))}
      </tbody>
    </Ledger>
  )
}
