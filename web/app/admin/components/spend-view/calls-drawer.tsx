'use client'

import { useState } from 'react'
import {
  ConnectionFooter,
  ConnectionRows,
  Drawer,
  fetchListJson,
  Field,
  Ledger,
  LedgerHead,
  Tag,
  Td,
  Th,
  Tr,
  useConnection,
  type Connection,
} from '../../ui/kit'
import type { SpendCalls } from '../../lib/api'

type SpendCall = SpendCalls['calls'][number]

/** `${BASE_PATH}/admin/api/spend/calls`: the calls, and their totals beside. */
interface CallsConnection
  extends Connection<SpendCall>, Omit<SpendCalls, 'calls'> {}
import { fmtCost, fmtDateTime, fmtInt, humanize } from '../../lib/format'
import { BASE_PATH } from '@/lib/base-path'

/**
 * The calls behind one purpose, newest first, with the unpriced cut as a
 * lens: a null cost is incomplete usage or pricing evidence, not a cheap call, so it
 * is its own question rather than the bottom of a cost sort.
 */
export function CallsDrawer({
  purpose,
  days,
  onClose,
}: {
  purpose: string | null
  days: number
  onClose: () => void
}) {
  const [unpricedOnly, setUnpricedOnly] = useState(false)
  const list = useConnection<SpendCall, CallsConnection>({
    query: JSON.stringify([purpose, days, unpricedOnly]),
    enabled: purpose !== null,
    nodeKey: (c) => c.id,
    fetchPage: (after, first, signal) => {
      const q = new URLSearchParams({
        purpose: purpose ?? '',
        days: String(days),
        first: String(first),
      })
      if (after) q.set('after', after)
      if (unpricedOnly) q.set('unpriced', 'true')
      return fetchListJson(`${BASE_PATH}/admin/api/spend/calls?${q}`, signal)
    },
  })
  const rows = list.nodes
  const totals = list.page?.totals ?? null

  return (
    <Drawer
      open={purpose !== null}
      onClose={onClose}
      title={
        <div className="min-w-0 truncate text-sm text-[var(--x-ink)]">
          {purpose
            ? `${humanize(purpose)} calls, last ${fmtInt(days)} days`
            : ''}
        </div>
      }
    >
      {purpose && (
        <div className="space-y-4">
          {/* The drawer title truncates the purpose; this is the
              untruncated copy, reachable without a hover. */}
          <Field label="Purpose" value={humanize(purpose)} />
          <div className="flex flex-wrap items-center gap-1.5">
            <Tag
              tone={unpricedOnly ? 'quiet' : 'accent'}
              onClick={() => setUnpricedOnly(false)}
            >
              Every call
            </Tag>
            <Tag
              tone={unpricedOnly ? 'accent' : 'quiet'}
              onClick={() => setUnpricedOnly(true)}
            >
              Unpriced only
            </Tag>
            {totals && (
              <span className="ml-auto text-xs text-[var(--x-slate)] tabular-nums">
                {fmtInt(totals.calls)} calls · {fmtCost(totals.cost_usd)}
                {totals.unpriced_calls > 0 && (
                  <span className="text-[var(--x-warn)]">
                    {' '}
                    · {fmtInt(totals.unpriced_calls)} unpriced
                  </span>
                )}
                {(totals.cache_write_unknown_calls ?? 0) > 0 && (
                  <span className="text-[var(--x-warn)]">
                    {' '}
                    · {fmtInt(totals.cache_write_unknown_calls ?? 0)}{' '}
                    cache-write counts unknown
                  </span>
                )}
              </span>
            )}
          </div>
          <div>
            <Ledger minW={640} busy={list.switching}>
              <LedgerHead>
                <Th>When</Th>
                <Th>Model</Th>
                <Th right>Tokens</Th>
                <Th right>Cost</Th>
                <Th>Key</Th>
              </LedgerHead>
              <tbody>
                {rows.map((c) => (
                  <Tr key={c.id} dense>
                    <Td
                      nowrap
                      className="text-xs text-[var(--x-slate)] tabular-nums"
                    >
                      {fmtDateTime(c.created_at)}
                    </Td>
                    <Td mono className="text-xs">
                      {c.model ?? ''}
                      {c.batched && (
                        <span className="ml-1.5 inline-flex">
                          <Tag tone="quiet">batched</Tag>
                        </span>
                      )}
                    </Td>
                    <Td num className="text-xs">
                      {fmtInt(c.total_tokens)}
                      {c.requests > 1 && (
                        <span className="block text-[11px] text-[var(--x-ash)]">
                          {fmtInt(c.requests)} requests
                        </span>
                      )}
                      {c.cached_tokens > 0 && (
                        <span className="block text-[11px] text-[var(--x-ash)]">
                          {fmtInt(c.cached_tokens)} cached
                        </span>
                      )}
                    </Td>
                    <Td num className="text-xs">
                      {c.cost_usd === null ? (
                        <span className="text-[var(--x-warn)]">unpriced</span>
                      ) : (
                        fmtCost(c.cost_usd)
                      )}
                    </Td>
                    <Td className="text-xs text-[var(--x-slate)]">
                      {c.key_source === 'owner'
                        ? 'shared'
                        : c.key_source === 'byo'
                          ? 'user'
                          : 'unattributed'}
                    </Td>
                  </Tr>
                ))}
                <ConnectionRows
                  list={list}
                  dense
                  cells={['short', 'text', 'num', 'num', 'short']}
                />
              </tbody>
            </Ledger>
            <ConnectionFooter
              list={list}
              noun="calls"
              empty="No calls in this window for this purpose."
            />
          </div>
        </div>
      )}
    </Drawer>
  )
}
