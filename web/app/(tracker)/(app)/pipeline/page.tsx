'use client'

import { useCallback, useEffect, useState } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import {
  ConnectionFooter,
  ConnectionRows,
  Drawer,
  Ledger,
  LedgerHead,
  SetFilter,
  PageHeader,
  Panel,
  RefreshButton,
  RowChevron,
  Skeleton,
  SubLine,
  TabRow,
  Tag,
  Td,
  Th,
  Toolbar,
  Tr,
  quietLink,
  useConnection,
  type SortState,
} from '@/app/admin/ui/kit'
import { fmtDate, fmtDateTime, fmtInt, humanize } from '@/app/admin/lib/format'
import { useDebouncedValue } from '@/app/admin/lib/use-debounced-value'
import { ViewBar } from '@/app/admin/ui/views'
import { trackerViewStore } from '@/lib/jobs/tracker/views'
import { listPipeline } from '@/lib/jobs/tracker/client'
import {
  type PipelineList,
  type PipelineRow,
  type PipelineStage,
  type PipelineSummary,
} from '@/lib/jobs/tracker/types'
import { PipelineDetailView } from '@/app/(tracker)/components/pipeline-detail'
import { JobDetailDrawer } from '@/app/(tracker)/components/job-detail-drawer'
import { asListError } from '@/app/(tracker)/components/list-error'

/**
 * Named questions rather than saved filters. Each is a SET of stages,
 * which is why the API needed comma-separated values: "over" is one
 * request, not three paged and merged.
 */
const LENSES: Array<{ label: string; stages: PipelineStage[] }> = [
  { label: 'Waiting', stages: ['applied', 'acknowledged'] },
  { label: 'Live', stages: ['interviewing', 'assessment', 'offer'] },
  { label: 'Over', stages: ['rejected', 'closed', 'withdrawn'] },
]

/**
 * The lenses against the served stage registry: Over is every terminal
 * stage the server names (a stage it adds lands there without a change
 * here); Waiting and Live keep their hand-picked split, which is a
 * judgement the registry does not carry.
 */
function lensesFor(
  meta: PipelineSummary['stage_meta'] | undefined,
): typeof LENSES {
  if (!meta || meta.length === 0) return LENSES
  const terminal = meta.filter((m) => m.terminal).map((m) => m.key)
  return LENSES.map((l) =>
    l.label === 'Over'
      ? { ...l, stages: terminal as PipelineStage[] }
      : {
          ...l,
          stages: l.stages.filter((st) => !terminal.includes(st)),
        },
  )
}

/** A lens is active when the current filter IS its set, so filtering by
 *  hand onto a lens lights it up rather than leaving both unselected. */
function sameStageSet(current: string | null, stages: string[]): boolean {
  if (!current) return false
  const a = current.split(',').filter(Boolean)
  if (a.length !== stages.length) return false
  const b = new Set(stages)
  return a.every((x) => b.has(x))
}

/** Where an application came from, as the row's second line says it. */
const ORIGIN: Record<string, string> = {
  tracker: 'from your board',
  apply: 'from the extension',
  email: 'from mail',
}

/**
 * What became of each application: every one, whether it started on the
 * board, in the extension or in the mail, with the stage its mail says it
 * is at.
 *
 * Stages are NOT a funnel and are deliberately not drawn as one. Each stage
 * is derived at read time from an application's events, terminal stages beat
 * progress regardless of arrival order, and nothing advances through them in
 * sequence: a funnel would assert a flow the model does not have. They are
 * counts against a shared denominator, and each one filters the table
 * beneath it rather than being a number you can only look at.
 */
export default function PipelinePage() {
  // Longest silence first: that IS the waiting question, and without it a
  // lens is an unordered list with the thing you want at the bottom.
  const [sort, setSort] = useState<SortState | null>({
    key: 'last_event_at',
    dir: 'asc',
  })
  const [provenance, setProvenance] = useState<string[]>([])
  const [tier, setTier] = useState<string[]>([])
  const [search, setSearch] = useState('')
  // Every keystroke was a query against 2,627 applications.
  const debouncedSearch = useDebouncedValue(search, 300)
  const [postingId, setPostingId] = useState<string | null>(null)

  const router = useRouter()
  const pathname = usePathname()
  const params = useSearchParams()
  // Stage lives in the URL so the summary counts can link to it and a view
  // of "everything at offer" is shareable.
  const stage = params.get('stage')
  // A stage in the link is a deep link: a default view yields to it.
  const [deepLinked] = useState(() => params.has('stage'))
  const rawId = params.get('id')
  const selectedId = rawId && /^\d+$/.test(rawId) ? Number(rawId) : null

  // Opening an application (from a posting's drawer, say) closes the
  // posting, so two drawers never stack.
  useEffect(() => {
    if (selectedId !== null) setPostingId(null)
  }, [selectedId])

  const setParam = useCallback(
    (key: string, value: string | null) => {
      const next = new URLSearchParams(params.toString())
      if (value === null) next.delete(key)
      else next.set(key, value)
      const qs = next.toString()
      router.push(qs ? `${pathname}?${qs}` : pathname, { scroll: false })
    },
    [params, pathname, router],
  )

  const list = useConnection<PipelineRow, PipelineList>({
    query: JSON.stringify([
      stage,
      provenance,
      tier,
      debouncedSearch,
      sort?.key ?? null,
      sort?.dir ?? null,
    ]),
    nodeKey: (r) => r.id,
    rememberAs: 'job-tracker:pipeline',
    fetchPage: (after, first) =>
      listPipeline({
        stage: stage ?? undefined,
        provenance: provenance.length > 0 ? provenance.join(',') : undefined,
        tier: tier.length > 0 ? tier.join(',') : undefined,
        q: debouncedSearch || undefined,
        sort: sort?.key,
        dir: sort?.dir,
        first,
        after,
      }).catch((e: unknown) => {
        throw asListError(e)
      }),
  })
  // The summary rides on every list read rather than being cached: a stage
  // is recomputed server-side on every read, so a remembered count would be
  // a stale derivation presented as current.
  const summary: PipelineSummary | null = list.page?.summary ?? null
  const summaryFailed = summary === null && list.status === 'error'

  // Exact sums of the server's per-stage counts, not a re-derivation: a
  // lens is a set of stages and the summary already counted each one.
  // Labels from the served registry when there is one; a stage set of
  // several keys (a lens) is labelled by its parts.
  const stageLabel = (key: string) =>
    key
      .split(',')
      .map(
        (k) =>
          summary?.stage_meta?.find((m) => m.key === k)?.label ?? humanize(k),
      )
      .join(', ')
  const lensCount = (stages: PipelineStage[]) =>
    summary ? stages.reduce((t, st) => t + (summary.stages[st] ?? 0), 0) : 0
  const filtered =
    !!stage || provenance.length > 0 || tier.length > 0 || !!debouncedSearch

  return (
    <div>
      <PageHeader
        title="Pipeline"
        count={list.total !== null ? fmtInt(list.total) : undefined}
        description="Every application, from your board, the extension or your mail, and where it stands by the mail that came back."
        actions={
          <RefreshButton onClick={list.refresh} loading={list.refreshing} />
        }
      />

      {/* One sentence, so no card and no measure cap. A placeholder line
          holds its place while it loads, so its arrival does not push the
          list down. */}
      {summary === null && !summaryFailed && (
        <div className="mb-4 text-sm leading-relaxed">
          <Skeleton className="inline-block h-3 w-full max-w-2xl align-middle" />
        </div>
      )}
      {summary && (
        <p className="mb-4 text-sm leading-relaxed text-[var(--x-slate)]">
          {fmtInt(summary.with_evidence)} of {fmtInt(summary.total)} have mail
          behind their stage; the other {fmtInt(summary.without_evidence)} have
          heard nothing yet, or what arrived is still being read.
        </p>
      )}

      <Panel flush>
        {/* Lenses, not a metric band. Counts are exact sums of the
            server's own per-stage figures. A lens with no applications
            renders NOTHING: a zero stage with a drill into an empty set is
            an affordance that lies. */}
        <div className="px-4 pt-3">
          <TabRow
            tabs={[
              {
                label: 'All',
                // null while loading holds the chip; undefined if it failed.
                count:
                  summary !== null
                    ? summary.total
                    : summaryFailed
                      ? undefined
                      : null,
                active: stage === null,
                onClick: () => setParam('stage', null),
              },
              // While the summary is still loading, the lenses render with
              // placeholder counts instead of popping in after it resolves.
              ...lensesFor(summary?.stage_meta)
                .filter((l) => summary === null || lensCount(l.stages) > 0)
                .map((l) => ({
                  label: l.label,
                  count:
                    summary !== null
                      ? lensCount(l.stages)
                      : summaryFailed
                        ? undefined
                        : null,
                  active: sameStageSet(stage, l.stages),
                  onClick: () =>
                    setParam(
                      'stage',
                      sameStageSet(stage, l.stages) ? null : l.stages.join(','),
                    ),
                })),
              ...(summary && summary.dismissed > 0
                ? [
                    {
                      label: 'Dismissed',
                      count: summary.dismissed,
                      active: stage === 'dismissed',
                      onClick: () =>
                        setParam(
                          'stage',
                          stage === 'dismissed' ? null : 'dismissed',
                        ),
                    },
                  ]
                : []),
            ]}
          />
        </div>
        <Toolbar
          search={search}
          onSearch={setSearch}
          placeholder="Search company, title…"
        >
          {stage && (
            <Tag
              tone="neutral"
              onClick={() => setParam('stage', null)}
              title="Clear the stage filter"
            >
              {stageLabel(stage)} ×
            </Tag>
          )}
          <SetFilter
            multi
            values={provenance}
            onChange={setProvenance}
            placeholder="Any origin"
            label="Origin"
            options={[
              { value: 'tracker', label: 'From your board' },
              { value: 'apply', label: 'From the extension' },
              { value: 'email', label: 'From mail' },
            ]}
          />
          <SetFilter
            multi
            values={tier}
            onChange={setTier}
            placeholder="Any match"
            label="How mail was matched"
            options={[
              { value: 'exact_link', label: 'Exact link' },
              { value: 'ats_company', label: 'ATS company' },
              { value: 'company_title', label: 'Company and title' },
              { value: 'derived', label: 'Derived' },
              { value: 'unmatched', label: 'Unmatched' },
            ]}
          />
        </Toolbar>
        <ViewBar
          surface="pipeline"
          store={trackerViewStore}
          pristine={!deepLinked}
          current={{
            stage: stage ?? '',
            provenance: provenance.join(','),
            tier: tier.join(','),
            q: search,
            sort: sort?.key ?? '',
            dir: sort?.dir ?? '',
          }}
          onApply={(p) => {
            const items = (v: string | undefined) =>
              (v ?? '')
                .split(',')
                .map((x) => x.trim())
                .filter(Boolean)
            setParam('stage', p.stage || null)
            setProvenance(items(p.provenance))
            setTier(items(p.tier))
            setSearch(p.q ?? '')
            setSort(
              p.sort
                ? {
                    // Views saved before the sort key was renamed.
                    key: p.sort === 'company_name' ? 'company' : p.sort,
                    dir: p.dir === 'asc' ? 'asc' : 'desc',
                  }
                : null,
            )
          }}
        />

        <Ledger minW={760} busy={list.switching}>
          <LedgerHead>
            <Th sortKey="company" sort={sort} onSort={setSort}>
              Application
            </Th>
            <Th sortKey="stage" sort={sort} onSort={setSort}>
              Stage
            </Th>
            <Th
              sortKey="applied_at"
              sort={sort}
              onSort={setSort}
              defaultDir="desc"
            >
              Applied
            </Th>
            <Th
              sortKey="last_event_at"
              sort={sort}
              onSort={setSort}
              defaultDir="desc"
            >
              Last heard
            </Th>
            <Th>On your board</Th>
            <td className="w-8" />
          </LedgerHead>
          <tbody>
            {list.nodes.map((r) => (
              <Tr
                key={r.id}
                onOpen={() => setParam('id', String(r.id))}
                label={`Open application for ${r.company_name || 'unknown company'}`}
              >
                <Td className="py-2">
                  <span className="block text-[var(--x-ink)]">
                    {r.company_name || 'Unknown company'}
                  </span>
                  <SubLine>
                    {r.title || 'no title recorded'}
                    {r.source_provenance &&
                      ORIGIN[r.source_provenance] &&
                      ` · ${ORIGIN[r.source_provenance]}`}
                    {r.dismissed_at && ' · dismissed'}
                  </SubLine>
                </Td>
                <Td className="py-2">
                  {/* A null stage is not missing data: nothing has been
                      heard about the application yet. A blank cell reads
                      as a failure to load. */}
                  {r.stage ? (
                    <Tag tone="neutral">{stageLabel(r.stage)}</Tag>
                  ) : (
                    <span className="text-xs text-[var(--x-ash)]">
                      nothing heard yet
                    </span>
                  )}
                </Td>
                <Td nowrap className="py-2 tabular-nums">
                  {fmtDate(r.applied_at)}
                </Td>
                <Td nowrap className="py-2 tabular-nums">
                  {r.last_event_at ? (
                    fmtDateTime(r.last_event_at)
                  ) : (
                    <span className="text-xs text-[var(--x-ash)]">
                      no mail yet
                    </span>
                  )}
                </Td>
                <Td className="py-2">
                  {/* Mail before the catalog is the normal case: most
                      applications have no posting, which is a thinner
                      record rather than a broken one. */}
                  {r.job_id !== null ? (
                    <button
                      type="button"
                      onClick={(e) => {
                        // The row opens the application; this opens the
                        // posting instead.
                        e.stopPropagation()
                        setPostingId(String(r.job_id))
                      }}
                      className={`text-left text-sm text-[var(--x-ink)] ${quietLink}`}
                    >
                      {r.board_status ?? 'Open the posting'}
                    </button>
                  ) : (
                    <span className="text-xs text-[var(--x-ash)]">
                      no posting
                    </span>
                  )}
                </Td>
                <RowChevron />
              </Tr>
            ))}
            <ConnectionRows
              list={list}
              cells={['wide', 'tag', 'short', 'text', 'text', 'chevron']}
            />
          </tbody>
        </Ledger>
        <ConnectionFooter
          list={list}
          noun="applications"
          empty={
            filtered
              ? 'No applications match these filters.'
              : 'No applications yet. They appear here as you apply from your board or with the extension, and as mail is matched to them.'
          }
        />
      </Panel>

      <Drawer
        open={selectedId !== null}
        onClose={() => setParam('id', null)}
        title={<div className="text-sm text-[var(--x-ink)]">Application</div>}
      >
        {selectedId !== null && (
          <PipelineDetailView
            id={selectedId}
            onChanged={list.refresh}
            onOpenPosting={(jobId) => {
              setParam('id', null)
              setPostingId(String(jobId))
            }}
          />
        )}
      </Drawer>
      <JobDetailDrawer
        jobId={postingId}
        onClose={() => setPostingId(null)}
        onRowPatched={() => list.refresh()}
      />
    </div>
  )
}
