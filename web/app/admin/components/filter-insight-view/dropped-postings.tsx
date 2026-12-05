'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { DrawerSection, EmptyText, quietLink, Skeleton } from '../../ui/kit'
import { fmtDay, fmtInt } from '../../lib/format'
import type { QueryRow } from '../../lib/types'
import { drillHref } from './drill'
import { BASE_PATH } from '@/lib/base-path'

/**
 * The postings this filter actually dropped, newest first: company,
 * title and the model's stated reason, straight from the verdict log
 * scoped to this prompt version. A page of rationale phrasings never
 * answered "what did it throw away"; eight real postings do, and the
 * link under them opens the whole set on Responses.
 */
export function DroppedPostings({ promptHash }: { promptHash: string }) {
  const [rows, setRows] = useState<QueryRow[] | null>(null)
  const [total, setTotal] = useState<number | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'error'>('loading')
  useEffect(() => {
    let cancelled = false
    setState('loading')
    const q = new URLSearchParams({
      check_type: 'custom',
      status: 'rejected',
      prompt_hash: promptHash,
      first: '8',
      sort: 'created_at',
      dir: 'desc',
    })
    fetch(`${BASE_PATH}/admin/api/queries?${q}`, { cache: 'no-store' })
      .then((r) =>
        r.ok ? r.json() : Promise.reject(new Error(String(r.status))),
      )
      .then((d: { nodes?: QueryRow[]; total_count?: number | null }) => {
        if (cancelled) return
        setRows(Array.isArray(d.nodes) ? d.nodes : [])
        setTotal(typeof d.total_count === 'number' ? d.total_count : null)
        setState('ok')
      })
      .catch(() => !cancelled && setState('error'))
    return () => {
      cancelled = true
    }
  }, [promptHash])

  return (
    <DrawerSection label="What it dropped, most recently">
      {state === 'loading' && <Skeleton className="h-32 w-full rounded" />}
      {state === 'error' && (
        <p className="text-xs text-[var(--x-danger)]">
          Could not load the postings this filter rejected; try a refresh.
        </p>
      )}
      {state === 'ok' && rows && rows.length === 0 && (
        <EmptyText>No rejected postings recorded for this version.</EmptyText>
      )}
      {state === 'ok' && rows && rows.length > 0 && (
        <ul className="divide-y divide-[var(--x-hair)]">
          {rows.map((r) => (
            <li key={r.id} className="py-2">
              <span className="flex flex-wrap items-baseline gap-x-2">
                <span className="text-sm text-[var(--x-ink)]">
                  {r.company || 'unknown company'}
                </span>
                <span className="text-xs text-[var(--x-slate)]">
                  {r.job_title || 'untitled role'}
                </span>
                <span className="ml-auto text-[11px] text-[var(--x-ash)] tabular-nums">
                  {fmtDay(r.created_at)}
                </span>
              </span>
              {/* The model's words, as data; clamped, with the full row on
                  Responses. */}
              {r.reason && (
                <span className="line-clamp-2 text-xs leading-relaxed text-[var(--x-ash)]">
                  &ldquo;{r.reason}&rdquo;
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {state === 'ok' && total !== null && total > (rows?.length ?? 0) && (
        <Link
          href={drillHref(promptHash)}
          className={`mt-2 inline-block text-xs text-[var(--x-slate)] ${quietLink}`}
        >
          all {fmtInt(total)} rejected postings on Responses
        </Link>
      )}
    </DrawerSection>
  )
}
