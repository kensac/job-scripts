'use client'

import { useState } from 'react'
import type { GateReport } from '../lib/review-decisions'
import { parseFilterScopeOptions } from '../lib/config-observability'
import { useJsonResource } from '../lib/use-json-resource'
import { fmtCost, fmtDateTime, fmtInt, humanize } from '../lib/format'
import {
  EmptyText,
  Ledger,
  LedgerHead,
  Notice,
  Menu,
  Panel,
  PanelHead,
  Skeleton,
  TableSkeleton,
  Td,
  Th,
  Tr,
} from '../ui/kit'
import { BASE_PATH } from '@/lib/base-path'

function parseReport(payload: unknown): GateReport {
  const data = payload as GateReport
  if (
    !Array.isArray(data?.rows) ||
    typeof data.coverage !== 'string' ||
    !data.avoided_cost
  )
    throw new Error('Invalid funnel response')
  return data
}

export function ReviewGateReport({
  days,
  revision,
}: {
  days: number
  revision: number
}) {
  const [scope, setScope] = useState<{ id: string; query: string } | null>(null)
  const options = useJsonResource(
    `${BASE_PATH}/admin/api/config/filter-scopes`,
    parseFilterScopeOptions,
    revision,
  )
  const { data, loading, error } = useJsonResource(
    `${BASE_PATH}/admin/api/review-gates/report?days=${days}${scope ? `&${scope.query}` : ''}`,
    parseReport,
    revision,
  )
  return (
    <Panel className="mb-4 min-w-0">
      <PanelHead title="Review gate funnel" />
      <div className="mb-3">
        {options.error && (
          <Notice tone="danger">
            Scope options are unavailable. The selected reporting scope is
            unchanged.
          </Notice>
        )}
        {options.loading && <Skeleton className="h-8 w-40" />}
        {options.data && (
          <Menu
            label="Reporting scope"
            value={scope?.id ?? null}
            placeholder="All boards and filters"
            options={options.data.scopes.map((item) => ({
              value: `${item.kind}:${item.id}`,
              label: `${item.name} (${item.kind === 'managed_board' ? 'board' : `user ${item.user_id}`})`,
            }))}
            onChange={(id) => {
              if (id === null) {
                setScope(null)
                return
              }
              const item = options.data?.scopes.find(
                (item) => `${item.kind}:${item.id}` === id,
              )
              if (item)
                setScope({
                  id,
                  query:
                    item.kind === 'managed_board'
                      ? `managed_board_id=${item.id}`
                      : `user=${item.user_id}&filter_id=${item.id}`,
                })
            }}
          />
        )}
      </div>
      {/* GateReportView's opening: two caption lines, then the table. */}
      {loading && (
        <div className="space-y-3">
          <Skeleton className="h-4 w-3/4" />
          <Skeleton className="h-4 w-1/2" />
          <TableSkeleton rows={3} cols={6} />
        </div>
      )}
      {error && (
        <Notice tone="danger">
          Review gate reporting is unavailable. Refresh to retry; no savings are
          inferred from missing data.
        </Notice>
      )}
      {data && <GateReportView data={data} />}
    </Panel>
  )
}

export function GateReportView({ data }: { data: GateReport }) {
  const estimate = data.avoided_cost
  return (
    <div className="min-w-0 space-y-3">
      <p className="text-xs text-[var(--x-slate)]">
        {data.population} {data.coverage}
      </p>
      <p className="text-xs text-[var(--x-slate)]">
        {fmtDateTime(data.window_start)} to {fmtDateTime(data.window_end)}.
        First recorded decision:{' '}
        {data.first_recorded_at === null
          ? 'None yet'
          : fmtDateTime(data.first_recorded_at)}
        .
      </p>
      {data.rows.length === 0 ? (
        <EmptyText>No durable review decisions in this window.</EmptyText>
      ) : (
        <Ledger minW={960}>
          <LedgerHead>
            <Th>Stage / mode / action</Th>
            <Th right>Decisions</Th>
            <Th right>Distinct jobs</Th>
            <Th>Linked outcomes</Th>
            <Th>Recorded cost</Th>
            <Th>Shadow comparison</Th>
          </LedgerHead>
          <tbody>
            {data.rows.map((row) => (
              <Tr key={`${row.stage}:${row.mode}:${row.action}`}>
                <Td>
                  {humanize(row.stage)} / {row.mode} / {row.action}
                </Td>
                <Td num>{fmtInt(row.decisions)}</Td>
                <Td num>{fmtInt(row.distinct_jobs)}</Td>
                <Td>
                  {fmtInt(row.recorded_outcomes)} outcomes
                  <br />
                  <span className="text-xs text-[var(--x-slate)]">
                    {fmtInt(row.without_recorded_outcome)} reviews without
                    outcome
                  </span>
                </Td>
                <Td>
                  {row.actual_cost_usd === null
                    ? 'Incomplete'
                    : fmtCost(row.actual_cost_usd)}
                  <br />
                  <span className="text-xs text-[var(--x-slate)]">
                    {fmtCost(row.known_cost_usd)} known;{' '}
                    {fmtInt(row.unpriced_outcomes)} unpriced
                  </span>
                </Td>
                <Td>
                  {row.mode === 'shadow' && row.stage !== 'detailed'
                    ? `${fmtInt(row.agreed_reject)} agreed; ${fmtInt(row.false_reject)} keep conflicts; ${fmtInt(row.unresolved)} unresolved outcomes`
                    : 'Not a shadow comparison'}
                </Td>
              </Tr>
            ))}
          </tbody>
        </Ledger>
      )}
      <p className="text-xs text-[var(--x-slate)]">
        {data.actual_cost_basis} Distinct jobs are per row and may overlap
        across rows. Zero conflicts without compared outcomes does not establish
        accuracy. Comparisons count outcomes, including retries, not unique
        jobs.
      </p>
      <div className="rounded border border-[var(--x-hair)] p-3">
        <div className="text-sm">
          Estimated avoided review cost:{' '}
          {estimate.estimated_avoided_cost_usd === null
            ? 'Unavailable'
            : fmtCost(estimate.estimated_avoided_cost_usd)}
        </div>
        <p className="mt-1 text-xs text-[var(--x-slate)]">{estimate.basis}</p>
        <p className="mt-1 text-xs text-[var(--x-slate)]">
          {fmtInt(estimate.estimated_decisions)} skipped decisions estimated;{' '}
          {fmtInt(estimate.unestimated_decisions)} without an estimate;{' '}
          {fmtInt(estimate.reference_outcomes)} reference outcomes. This amount
          is not subtracted from recorded spend.
        </p>
      </div>
    </div>
  )
}
