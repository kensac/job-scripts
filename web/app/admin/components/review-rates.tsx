'use client'

import { useEffect, useState } from 'react'
import {
  Ledger,
  LedgerHead,
  LoadState,
  Panel,
  RefreshButton,
  SectionLabel,
  Signal,
  TableSkeleton,
  Td,
  Th,
} from '../ui/kit'
import { fmtInt, humanize } from '../lib/format'
import type { ReviewRates } from '../lib/api'
import { BASE_PATH } from '@/lib/base-path'

/**
 * Whether the matcher is right, asked per tier because that is the only
 * form of the question with an actionable answer: "is `ats_company` at
 * medium confidence right" decides whether that tier keeps attaching mail
 * unattended, while "is the matcher right" decides nothing.
 *
 * Read-only on purpose. Confirming and rejecting belong to the person
 * whose mail it is, in the tracker's own inbox; an admin surface that
 * could answer for them would be a second write path into the same log.
 */
export function ReviewRatesView() {
  const [data, setData] = useState<ReviewRates | null>(null)
  const [state, setState] = useState<'loading' | 'ok' | 'missing' | 'error'>(
    'loading',
  )
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    setState('loading')
    fetch(`${BASE_PATH}/admin/api/resolve-rates`, { cache: 'no-store' })
      .then(async (r) => {
        if (r.status === 404) {
          setState('missing')
          return null
        }
        if (!r.ok) throw new Error(String(r.status))
        return (await r.json()) as ReviewRates
      })
      .then((d) => {
        if (!d) return
        setData(d)
        setState('ok')
      })
      .catch(() => setState('error'))
  }, [reloadKey])

  return (
    <div className="mt-4">
      <div className="mb-2 flex items-baseline justify-between">
        <SectionLabel>Is the matcher right</SectionLabel>
        <RefreshButton
          onClick={() => setReloadKey((k) => k + 1)}
          loading={state === 'loading'}
        />
      </div>

      {state === 'missing' && <LoadState state="missing" noun="review rates" />}
      {/* Never an empty table: a failed fetch that rendered as "no tiers"
          would read as "the matcher has attached nothing". */}
      {state === 'error' && <LoadState state="error" noun="review rates" />}

      {state === 'loading' && !data && <TableSkeleton rows={5} cols={7} />}

      {state === 'ok' && data && (
        <Panel flush>
          <div className="px-4 pt-3">
            <Signal>
              {data.reviewed === 0 ? (
                <>
                  No attachment has ever been reviewed by a person, so no tier
                  has a confirm rate yet. {fmtInt(data.never_reviewed)} stand
                  unchecked.
                </>
              ) : (
                <>
                  {fmtInt(data.reviewed)} attachments have been reviewed and{' '}
                  {fmtInt(data.never_reviewed)} never have. A tier with nothing
                  reviewed has no rate rather than a rate of zero.
                </>
              )}
            </Signal>
          </div>
          <Ledger minW={620}>
            <LedgerHead>
              <Th>Tier</Th>
              <Th>Confidence</Th>
              <Th right>Attached</Th>
              <Th right>Reviewed</Th>
              <Th right>Confirmed</Th>
              <Th right>Rejected</Th>
              <Th right>Confirm rate</Th>
            </LedgerHead>
            <tbody>
              {data.by_method.map((m) => (
                <tr
                  key={`${m.method}:${m.confidence ?? ''}`}
                  className="border-b border-[var(--x-hair)] last:border-0"
                >
                  <Td className="py-2">{humanize(m.method)}</Td>
                  <Td muted className="py-2">
                    {m.confidence ? humanize(m.confidence) : ''}
                  </Td>
                  <Td num className="py-2">
                    {fmtInt(m.attached)}
                  </Td>
                  <Td num className="py-2">
                    {fmtInt(m.reviewed)}
                  </Td>
                  <Td num className="py-2">
                    {fmtInt(m.confirmed)}
                  </Td>
                  <Td num className="py-2">
                    {fmtInt(m.rejected)}
                  </Td>
                  {/*
                    Absent is not zero. A tier nobody has checked gets the
                    server's own words ("not measured"), because 0% would
                    assert the tier is always wrong - and today every tier
                    is in exactly that state, so a zero here would read as
                    an indictment of the whole matcher.
                  */}
                  <Td className="py-2 text-right">
                    {m.confirm_rate === undefined ? (
                      <span className="text-[var(--x-ash)]">
                        {m.note ?? 'not measured'}
                      </span>
                    ) : (
                      <span className="tabular-nums">
                        {(m.confirm_rate * 100).toFixed(1)}%
                      </span>
                    )}
                  </Td>
                </tr>
              ))}
            </tbody>
          </Ledger>
        </Panel>
      )}
    </div>
  )
}
