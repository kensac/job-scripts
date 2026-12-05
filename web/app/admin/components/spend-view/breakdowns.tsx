'use client'

import { useState } from 'react'
import Link from 'next/link'
import {
  Ledger,
  LedgerHead,
  Panel,
  quietLink,
  RowChevron,
  Td,
  Th,
  Tr,
} from '../../ui/kit'
import type { AdminSpend } from '../../lib/api'
import { fmtCost, fmtInt, fmtPct, humanize } from '../../lib/format'
import { CallsDrawer } from './calls-drawer'

// The preferred count name when the row carries it, its alias otherwise.
const records = (r: { calls: number; ledger_rows?: number }) =>
  r.ledger_rows ?? r.calls
const unknownModel = (r: { calls: number; unknown_model_calls?: number }) =>
  r.unknown_model_calls ?? 0

/** Where the money goes, by purpose. It owns the drawer its rows open. */
export function PurposePanel({ data }: { data: AdminSpend }) {
  const ledgerRows = data.ledger?.totals
  const purposes = data.ledger?.by_purpose ?? data.by_purpose
  // The purpose whose calls are open in the drawer.
  const [openPurpose, setOpenPurpose] = useState<string | null>(null)
  return (
    <>
      {purposes && purposes.length > 0 && (
        <Panel flush>
          <div className="px-4 pt-3 pb-1">
            <h2 className="text-sm text-[var(--x-ink)]">
              Where the money goes
            </h2>
            <p className="mt-1 text-xs text-[var(--x-slate)]">
              Every record by the purpose that made it, including work that
              never touches a posting.
              {ledgerRows ? ' Estimated from the recorded rates.' : ''}
            </p>
          </div>
          <Ledger minW={640}>
            <LedgerHead>
              <Th>Purpose</Th>
              <Th right>Cost</Th>
              <Th right>Cache write</Th>
              <Th right>Records</Th>
              <Th right>Batched</Th>
              <td className="w-8" />
            </LedgerHead>
            <tbody>
              {/* A purpose opens the records behind it: the totals were a
                  dead end by construction, readable and never openable. */}
              {purposes.map((p) => (
                <Tr
                  key={p.purpose}
                  onOpen={() => setOpenPurpose(p.purpose)}
                  label={`Open ${humanize(p.purpose)} records`}
                >
                  <Td className="py-2">
                    {humanize(p.purpose)}
                    {/* Not free work: work nobody priced. */}
                    {p.unpriced_calls > 0 && (
                      <span className="text-[var(--x-warn)]">
                        {' '}
                        {fmtInt(p.unpriced_calls)} unpriced
                      </span>
                    )}
                    {unknownModel(p) > 0 && (
                      <span className="text-[var(--x-warn)]">
                        {' '}
                        {fmtInt(unknownModel(p))} unknown model
                      </span>
                    )}
                    {(p.cache_write_unknown_calls ?? 0) > 0 && (
                      <span className="text-[var(--x-warn)]">
                        {' '}
                        {fmtInt(p.cache_write_unknown_calls ?? 0)} cache-write
                        counts unknown
                      </span>
                    )}
                  </Td>
                  <Td num className="py-2">
                    {fmtCost(p.cost_usd)}
                  </Td>
                  <Td num className="py-2">
                    {p.cache_write_tokens == null ? (
                      <span className="text-[var(--x-warn)]">
                        {(p.cache_write_unknown_calls ?? 0) > 0
                          ? `${fmtInt(p.cache_write_unknown_calls ?? 0)} unknown`
                          : 'not reported'}
                      </span>
                    ) : (
                      fmtInt(p.cache_write_tokens)
                    )}
                  </Td>
                  <Td num className="py-2">
                    {fmtInt(records(p))}
                  </Td>
                  {/* The half-price share, and the main cost lever. */}
                  <Td num className="py-2">
                    {p.calls > 0 ? fmtPct(p.batched_calls, p.calls) : ''}
                  </Td>
                  <RowChevron />
                </Tr>
              ))}
            </tbody>
          </Ledger>
        </Panel>
      )}

      <CallsDrawer
        purpose={openPurpose}
        days={data.window.days}
        onClose={() => setOpenPurpose(null)}
      />
    </>
  )
}

export function CheckTypePanel({
  rows,
}: {
  rows: AdminSpend['by_check_type']
}) {
  return (
    <Panel flush>
      <div className="px-4 pt-3 pb-1">
        <h2 className="text-sm text-[var(--x-ink)]">By check type</h2>
      </div>
      <Ledger minW={560}>
        <LedgerHead>
          <Th>Check</Th>
          <Th right>Records</Th>
          <Th right>Batched</Th>
          <Th right>Cost</Th>
        </LedgerHead>
        <tbody>
          {rows.map((c) => (
            <Tr key={c.check_type}>
              <Td className="py-2">{humanize(c.check_type)}</Td>
              <Td num className="py-2">
                {fmtInt(c.calls)}
              </Td>
              <Td num className="py-2">
                {fmtInt(c.batched_calls)}
              </Td>
              <Td className="py-2 text-right">
                <span className="tabular-nums">{fmtCost(c.cost_usd)}</span>
                {c.joint_call_rows > 0 && (
                  <span className="block text-[11px] text-[var(--x-slate)]">
                    low because {fmtInt(c.joint_call_rows)} verdicts came from
                    joint calls whose cost is booked to closed
                  </span>
                )}
              </Td>
            </Tr>
          ))}
        </tbody>
      </Ledger>
    </Panel>
  )
}

export function ModelPanel({ data }: { data: AdminSpend }) {
  const models = data.ledger?.by_model ?? data.by_model
  return (
    <Panel flush>
      <div className="flex items-baseline justify-between px-4 pt-3 pb-1">
        <h2 className="text-sm text-[var(--x-ink)]">By model</h2>
        <Link
          href="/admin/models"
          className={`text-xs text-[var(--x-slate)] ${quietLink}`}
        >
          configure models
        </Link>
      </div>
      <Ledger>
        <LedgerHead>
          <Th>Model</Th>
          <Th right>Records</Th>
          <Th right>Tokens</Th>
          <Th right>Cost</Th>
        </LedgerHead>
        <tbody>
          {models.map((m) => (
            <Tr key={m.model}>
              <Td mono className="py-2">
                {m.model}
              </Td>
              <Td num className="py-2">
                {fmtInt(records(m))}
              </Td>
              <Td num className="py-2">
                {fmtInt(m.total_tokens)}
              </Td>
              <Td className="py-2 text-right">
                <span className="tabular-nums">{fmtCost(m.cost_usd)}</span>
                {m.unpriced_calls > 0 && (
                  <span className="block text-[11px] text-[var(--x-warn)]">
                    {fmtInt(m.unpriced_calls)} records have no recorded cost:
                    usage or pricing evidence is incomplete
                  </span>
                )}
                {unknownModel(m) > 0 && (
                  <span className="block text-[11px] text-[var(--x-warn)]">
                    {fmtInt(unknownModel(m))} records have no model identity:
                    cost unknown, not zero
                  </span>
                )}
              </Td>
            </Tr>
          ))}
        </tbody>
      </Ledger>
    </Panel>
  )
}
