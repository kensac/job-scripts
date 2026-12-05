'use client'

import { useEffect, useMemo, useState } from 'react'
import { ArrowLeft } from 'lucide-react'
import {
  Band,
  BandSkeleton,
  Btn,
  EmptyText,
  Ledger,
  LedgerHead,
  LoadState,
  Metric,
  PageHeader,
  Panel,
  PanelHead,
  quietLink,
  Skeleton,
  Tag,
  taskTone,
  Td,
  Th,
  Tr,
} from '@/app/admin/ui/kit'
import { fmtDateTime, fmtInt, humanize } from '@/app/admin/lib/format'
import type { AdminUserDetail } from '@/app/admin/lib/api'
import { SpendSparkline } from './spend-sparkline'
import { BASE_PATH } from '@/lib/base-path'

export function KeyTag({
  hasByo,
  provider,
}: {
  hasByo: boolean
  provider: string | null
}) {
  // Indigo never marks status: both states are quiet facts, not actions.
  return hasByo ? (
    <Tag tone="neutral">own key ({provider ?? '?'})</Tag>
  ) : (
    <Tag tone="quiet">shared key</Tag>
  )
}

/** This week's owner-key spend against the cap, and the groups granting it. */
function BudgetTag({
  budget,
}: {
  budget: NonNullable<AdminUserDetail['budget']>
}) {
  const cap = budget.weekly_token_budget
  const grantedBy = budget.granted_by ?? []
  return (
    <Tag
      tone={cap !== null && budget.spent_this_week >= cap ? 'danger' : 'quiet'}
    >
      {cap === null
        ? 'uncapped'
        : `${fmtInt(budget.spent_this_week)} / ${fmtInt(cap)} tokens this wk`}
      {grantedBy.length > 0
        ? ` · via ${grantedBy.map((g) => g.group_name).join(', ')}`
        : ''}
    </Tag>
  )
}

// Mirrors UserDetail's loaded order: the tag row, the six-metric band,
// then the two panel columns.
function DetailSkeleton() {
  return (
    <div className="space-y-4">
      <Skeleton className="h-[22px] w-72" />
      <BandSkeleton cols={6} />
      <div className="grid gap-4 lg:grid-cols-2">
        <Skeleton className="h-64" />
        <Skeleton className="h-64" />
      </div>
    </div>
  )
}

export function UserDetail({ id, onBack }: { id: number; onBack: () => void }) {
  const [detail, setDetail] = useState<AdminUserDetail | null>(null)
  const [failed, setFailed] = useState(false)
  const [allSourceTags, setAllSourceTags] = useState(false)

  useEffect(() => {
    setDetail(null)
    setFailed(false)
    fetch(`${BASE_PATH}/admin/api/users/${id}`, { cache: 'no-store' })
      .then((r) =>
        r.ok ? r.json() : Promise.reject(new Error(String(r.status))),
      )
      .then(setDetail)
      .catch(() => setFailed(true))
  }, [id])

  const spend30d = useMemo(
    () => (detail?.spend_by_day ?? []).reduce((a, r) => a + r.tokens, 0),
    [detail],
  )

  return (
    <div>
      <PageHeader
        title={
          detail
            ? detail.user.name || detail.user.email || `User ${id}`
            : `User ${id}`
        }
        // A blank line while loading holds the email's line, so the page
        // does not drop by one when it arrives.
        description={detail ? (detail.user.email ?? undefined) : '\u00a0'}
        actions={
          <Btn variant="outline" onClick={onBack}>
            <ArrowLeft className="h-3.5 w-3.5" strokeWidth={1.5} />
            All users
          </Btn>
        }
      />

      {failed && <LoadState state="error" noun="this user" />}
      {!failed && detail === null && <DetailSkeleton />}
      {detail !== null && (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center gap-1.5">
            <KeyTag
              hasByo={detail.user.has_byo_key}
              provider={detail.user.ai_provider}
            />
            {detail.user.ai_model && (
              <Tag tone="quiet">{detail.user.ai_model}</Tag>
            )}
            {detail.user.bypass_sponsorship_filter && (
              <Tag tone="neutral">bypasses sponsorship filter</Tag>
            )}
            {detail.budget?.owner_key && <BudgetTag budget={detail.budget} />}
            {detail.user.groups.map((g) => (
              <Tag key={g} tone="quiet">
                {g}
              </Tag>
            ))}
            <span className="ml-auto text-xs text-[var(--x-slate)] tabular-nums">
              joined{' '}
              {detail.user.created_at
                ? fmtDateTime(detail.user.created_at)
                : ''}{' '}
              · last seen{' '}
              {detail.user.last_seen_at
                ? fmtDateTime(detail.user.last_seen_at)
                : ''}
            </span>
          </div>

          <Band cols={6}>
            <Metric
              label="Board rows"
              value={fmtInt(detail.board.reduce((a, b) => a + b.count, 0))}
            />
            <Metric
              label="Filters"
              value={fmtInt(detail.filters.filter((f) => f.enabled).length)}
            />
            <Metric label="Sources" value={fmtInt(detail.sources.length)} />
            <Metric
              label="Uploads"
              value={fmtInt(detail.uploads?.total ?? 0)}
              caption={
                detail.uploads?.failed
                  ? `${fmtInt(detail.uploads.failed)} failed`
                  : undefined
              }
            />
            <Metric
              label="Open reports"
              value={fmtInt(detail.reports?.open ?? 0)}
            />
            <Metric label="Tokens (30d)" value={fmtInt(spend30d)} />
          </Band>

          <div className="grid gap-4 lg:grid-cols-2">
            <div className="space-y-4">
              <Panel>
                <PanelHead title="Spend, last 30 days" className="mb-2" />
                {detail.spend_by_day.length === 0 ? (
                  <EmptyText>No API usage in the last 30 days.</EmptyText>
                ) : (
                  <SpendSparkline rows={detail.spend_by_day} />
                )}
              </Panel>

              <Panel flush>
                <PanelHead title="Spend by purpose, all time" flush />
                {detail.spend_by_purpose.length === 0 ? (
                  <EmptyText>No API usage recorded.</EmptyText>
                ) : (
                  <Ledger>
                    <LedgerHead>
                      <Th>Purpose</Th>
                      <Th>Model</Th>
                      <Th right>Calls</Th>
                      <Th right>Tokens</Th>
                    </LedgerHead>
                    <tbody>
                      {detail.spend_by_purpose.map((r, i) => (
                        <Tr key={i} dense>
                          <Td className="text-xs">{r.purpose ?? ''}</Td>
                          <Td mono className="text-[var(--x-slate)]">
                            {r.model ?? ''}
                          </Td>
                          <Td num className="text-xs">
                            {fmtInt(r.calls)}
                          </Td>
                          <Td num className="text-xs">
                            {fmtInt(r.tokens)}
                          </Td>
                        </Tr>
                      ))}
                    </tbody>
                  </Ledger>
                )}
              </Panel>

              <Panel flush>
                <PanelHead title="Recent worker tasks" flush />
                {detail.recent_tasks.length === 0 ? (
                  <EmptyText>No tasks for this user yet.</EmptyText>
                ) : (
                  <Ledger>
                    <LedgerHead>
                      <Th>Id</Th>
                      <Th>Kind</Th>
                      <Th>Status</Th>
                      <Th>Worker</Th>
                      <Th right>When</Th>
                    </LedgerHead>
                    <tbody>
                      {detail.recent_tasks.map((t) => (
                        <Tr key={t.id} dense>
                          <Td
                            mono
                            className="text-[var(--x-slate)] tabular-nums"
                          >
                            {t.id}
                          </Td>
                          <Td mono>{t.kind}</Td>
                          <Td>
                            <Tag tone={taskTone(t.status)}>{t.status}</Tag>
                          </Td>
                          <Td mono nowrap className="text-[var(--x-slate)]">
                            {t.worker ?? ''}
                          </Td>
                          <Td
                            num
                            nowrap
                            className="text-xs text-[var(--x-slate)]"
                          >
                            {t.created_at ? fmtDateTime(t.created_at) : ''}
                          </Td>
                        </Tr>
                      ))}
                    </tbody>
                  </Ledger>
                )}
              </Panel>
            </div>

            <div className="space-y-4">
              <Panel flush>
                <PanelHead title="Board breakdown" flush />
                {detail.board.length === 0 ? (
                  <EmptyText>Empty board.</EmptyText>
                ) : (
                  <Ledger>
                    <LedgerHead>
                      <Th>Status</Th>
                      <Th right>Rows</Th>
                      <Th right>Hidden</Th>
                    </LedgerHead>
                    <tbody>
                      {detail.board.map((b) => (
                        <Tr key={b.status} dense>
                          <Td className="text-xs">{humanize(b.status)}</Td>
                          <Td num className="text-xs">
                            {fmtInt(b.count)}
                          </Td>
                          <Td num className="text-xs text-[var(--x-slate)]">
                            {b.hidden > 0 ? fmtInt(b.hidden) : ''}
                          </Td>
                        </Tr>
                      ))}
                    </tbody>
                  </Ledger>
                )}
              </Panel>

              <Panel flush>
                <PanelHead title="Filters" flush />
                {detail.filters.length === 0 ? (
                  <EmptyText>No filters configured.</EmptyText>
                ) : (
                  <Ledger>
                    <LedgerHead>
                      <Th>Name</Th>
                      <Th>State</Th>
                      <Th>On ambiguous</Th>
                      <Th right>Updated</Th>
                    </LedgerHead>
                    <tbody>
                      {detail.filters.map((f) => (
                        <Tr key={f.id} dense>
                          <Td className="text-xs">{f.name}</Td>
                          <Td>
                            <Tag tone={f.enabled ? 'good' : 'quiet'}>
                              {f.enabled ? 'enabled' : 'off'}
                            </Tag>
                          </Td>
                          <Td className="text-xs text-[var(--x-slate)]">
                            {f.on_ambiguous ?? ''}
                            {f.fail_closed ? ' · fail closed' : ''}
                          </Td>
                          <Td
                            num
                            nowrap
                            className="text-xs text-[var(--x-slate)]"
                          >
                            {f.updated_at ? fmtDateTime(f.updated_at) : ''}
                          </Td>
                        </Tr>
                      ))}
                    </tbody>
                  </Ledger>
                )}
              </Panel>

              <Panel>
                <PanelHead title="Subscribed sources" className="mb-2" />
                {detail.sources.length === 0 ? (
                  <EmptyText>No sources subscribed.</EmptyText>
                ) : (
                  <>
                    {/* A bundle-subscribed user carries hundreds of names;
                        a wall of 235 tags identifies nothing. The first
                        thirty stand for the shape, the count is the fact. */}
                    <div className="flex flex-wrap gap-1.5">
                      {detail.sources
                        .slice(0, allSourceTags ? undefined : 30)
                        .map((s) => (
                          <Tag key={s} tone="quiet">
                            {s}
                          </Tag>
                        ))}
                    </div>
                    {detail.sources.length > 30 && (
                      <button
                        type="button"
                        className={`mt-2 text-xs ${quietLink}`}
                        onClick={() => setAllSourceTags((v) => !v)}
                      >
                        {allSourceTags
                          ? 'Show fewer'
                          : `Show all ${fmtInt(detail.sources.length)}`}
                      </button>
                    )}
                  </>
                )}
              </Panel>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
