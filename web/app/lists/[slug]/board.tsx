'use client'

import { useCallback, useEffect, useRef, useState, useTransition } from 'react'
import { useRouter, useSearchParams } from 'next/navigation'
import {
  Btn,
  ConnectionFooter,
  ConnectionRows,
  FooterBar,
  Th,
  ThemeToggle,
  Ledger,
  LedgerHead,
  Menu,
  MultiMenu,
  IncludeExcludeMenu,
  ActiveFilters,
  EmptyText,
  type ListWindow,
  Toolbar,
  Input,
  type SortState,
} from '@/app/admin/ui/kit'
import { fmtInt } from '@/app/admin/lib/format'
import {
  PICK_PARAMS,
  REQUIREMENT_VALUES,
  type FacetValue,
  type PublicFacets,
  type PublicJobCard,
  type PublicJobList,
  type RequirementField,
} from '@/lib/jobs/lists/types'
import { placeLabel } from '@/lib/jobs/tracker/column-filters'
import { usePublicBoardWindow } from '@/lib/jobs/lists/use-public-board-window'
import { cn } from '@/lib/utils'
import {
  COLUMNS,
  EXPANDED_ONLY,
  JobCard,
  JobRow,
  type ColumnKey,
} from '../job-rows'
import { useColumnPrefs } from '../columns'
import { ColumnsMenu } from '../columns-menu'
import { FeedbackModal, type FeedbackTarget } from '../feedback'
import { JobDrawer } from '../job-drawer'
import { CopyLinkButton } from '../copy-link'
import { ListsCredit } from '../lists-credit'

/**
 * The board.
 *
 * Order, search and every filter are the SERVER's: the list is
 * cursor-paged, so sorting what happens to be loaded would reorder a page
 * against a list that never moved. Every one of them drives the
 * endpoint's own `sort`/`dir`/`q`/`terms`, and every one of them lives in
 * the URL, so a view can be linked, refreshed and walked back through.
 *
 * The first page arrives server rendered for the crawler and the first
 * paint. This takes over the moment a person changes anything.
 */

const SORT_OPTIONS = [
  { value: 'posted', label: 'Date posted' },
  { value: 'added', label: 'Added to list' },
  { value: 'company', label: 'Company' },
  { value: 'title', label: 'Title' },
  { value: 'comp', label: 'Compensation' },
]

export function Board({
  slug,
  initial,
  initialSort,
  initialDir,
  initialQuery,
  savedColumns,
  termOptions,
  expanded,
  publicUrl,
}: {
  slug: string
  initial: PublicJobList
  initialSort: string
  initialDir: string
  initialQuery: string
  /** The column layout cookie as the server read it; parsed here. */
  savedColumns?: string
  termOptions: string[]
  /** The expanded contract is deployed (proved by `job_id` on the cards).
   *  Without it, sorting and filtering are not offered, because the older
   *  API ignores unknown query parameters and a control that silently
   *  does nothing is worse than one that is not there. */
  expanded: boolean
  publicUrl: string
}) {
  const router = useRouter()
  const params = useSearchParams()
  const [navigating, startNavigation] = useTransition()
  const { jobs, hasMore, total, busy, error, loadMore } = usePublicBoardWindow(
    slug,
    initial,
    params.toString(),
  )
  // The first page is the server's (crawlable, and a navigation's own
  // result), so the list is always answered here: only later pages load,
  // fail and retry in the browser. While a navigation is on its way the
  // window it would extend is about to retire, so nothing new is asked.
  const list: ListWindow = {
    shown: jobs.length,
    total,
    status: 'ready',
    failure: error ? { kind: 'more', message: error } : null,
    hasNextPage: hasMore,
    paged: jobs.length > initial.jobs.length,
    loadingMore: busy || navigating,
    loadMore: () => void loadMore(),
    retry: () => void loadMore(),
  }
  const [search, setSearch] = useUrlText(initialQuery, navigating)
  const [open, setOpen] = useState<PublicJobCard | null>(null)
  const [feedback, setFeedback] = useState<FeedbackTarget | null>(null)
  const { prefs, toggle, move, reorder, reset } = useColumnPrefs(
    slug,
    savedColumns,
  )
  // Which column is being dragged, and which header it is currently over.
  const [dragKey, setDragKey] = useState<ColumnKey | null>(null)
  const [overKey, setOverKey] = useState<ColumnKey | null>(null)

  // What this deployment can fill, intersected with what the reader
  // chose to see, in the order they put them.
  const available = new Set(
    COLUMNS.map((c) => c.key).filter((k) => expanded || !EXPANDED_ONLY.has(k)),
  )
  const visible = prefs.order
    .filter((k) => available.has(k) && !prefs.hidden.includes(k))
    .map((k) => COLUMNS.find((c) => c.key === k)!)

  const sort: SortState = {
    key: initialSort,
    dir: initialDir === 'asc' ? 'asc' : 'desc',
  }

  /** One place builds the query, so the URL and the fetch cannot drift. */
  const query = useCallback(
    (over: Over) => {
      const q = new URLSearchParams(params.toString())
      for (const [k, v] of Object.entries(over)) {
        q.delete(k)
        for (const one of Array.isArray(v) ? v : [v]) if (one) q.append(k, one)
      }
      return q
    },
    [params],
  )

  const apply = useCallback(
    (over: Over) => {
      startNavigation(() =>
        router.replace(`?${query(over)}`, { scroll: false }),
      )
    },
    [query, router],
  )

  const onSort = (next: SortState) =>
    apply({ sort: next.key, dir: next.dir, cursor: '' })
  const shareQuery = query({ cursor: '', limit: '' }).toString()
  const chips = activeFilters(params, (over) => apply({ ...over, cursor: '' }))

  return (
    <>
      {/* One toolbar row, like the internal board's. The controls the
          older deployment cannot honour are absent from it; the copy
          link is not one of them, so the row always has a reason to
          exist. */}
      <Toolbar
        search={search}
        onSearch={(v) => {
          setSearch(v)
          apply({ q: v, cursor: '' })
        }}
        placeholder="Search title or company…"
        filters={
          expanded ? (
            <PublicFilters
              params={params}
              facets={initial.facets ?? null}
              termOptions={termOptions}
              discovery={initial.matched_count !== undefined}
              navigating={navigating}
              onApply={(over) => apply({ ...over, cursor: '' })}
            />
          ) : undefined
        }
        filterCount={chips.length}
      >
        {expanded && (
          <Menu
            value={sort.key}
            onChange={(v) => v && apply({ sort: v, cursor: '' })}
            required
            label="Sort"
            options={SORT_OPTIONS}
          />
        )}
        {/* Columns belong to the table, which a phone does not get. */}
        <span className="hidden md:contents">
          <ColumnsMenu
            prefs={prefs}
            available={available}
            onToggle={toggle}
            onMove={move}
            onReset={reset}
          />
        </span>
        <CopyLinkButton
          url={`${publicUrl}${shareQuery ? `?${shareQuery}` : ''}`}
        />
        <ThemeToggle />
      </Toolbar>
      <ActiveFilters filters={chips} />

      {/* Overlaid on the scroll area rather than above it, so a filter
          change does not push the table down and back up. The status
          region is always mounted so a screen reader hears it fill. */}
      <div className="relative flex min-h-0 flex-1 flex-col">
        <p
          role="status"
          className={cn(
            'pointer-events-none absolute top-2 right-3 z-10 rounded border border-[var(--x-hair)] bg-[var(--x-card)] px-2 py-1 text-xs text-[var(--x-slate)]',
            !navigating && 'sr-only',
          )}
        >
          {navigating ? 'Updating results…' : ''}
        </p>
        <div
          className="min-h-0 flex-1 overflow-auto"
          aria-busy={busy || navigating}
        >
          {jobs.length === 0 ? (
            <EmptyText>
              {initialQuery || chips.length > 0
                ? 'Nothing on this list matches that.'
                : 'Nothing on this list right now. It fills as new postings match.'}
            </EmptyText>
          ) : (
            <>
              <ul className="md:hidden">
                {jobs.map((job) => (
                  <JobCard
                    key={job.job_id ?? job.url}
                    job={job}
                    onOpen={() => setOpen(job)}
                  />
                ))}
              </ul>
              {/* Fixed layout from the column widths, so the columns do not
                re-measure each time Load more appends rows. */}
              <div className="hidden md:block">
                <Ledger
                  minW={visible.reduce((n, c) => n + c.w, 0)}
                  className="table-fixed"
                >
                  <colgroup>
                    {visible.map((c) => (
                      <col key={c.key} style={{ width: c.w }} />
                    ))}
                  </colgroup>
                  <LedgerHead>
                    {visible.map((c) => {
                      const sortable = expanded && 'sort' in c && c.sort
                      return (
                        <Th
                          key={c.key}
                          sortKey={sortable ? c.sort : undefined}
                          sort={sort}
                          onSort={sortable ? onSort : undefined}
                          defaultDir={
                            c.key === 'company' || c.key === 'title'
                              ? 'asc'
                              : 'desc'
                          }
                          // Headers drag to reorder, like the internal board's.
                          // The buttons in the Columns menu do the same job for
                          // a keyboard or a finger, because drag is the one
                          // gesture that has neither.
                          draggable
                          onDragStart={(e) => {
                            setDragKey(c.key)
                            e.dataTransfer.effectAllowed = 'move'
                            // Firefox does not start a drag without payload.
                            e.dataTransfer.setData('text/plain', c.key)
                          }}
                          onDragOver={(e) => {
                            if (!dragKey || dragKey === c.key) return
                            e.preventDefault()
                            e.dataTransfer.dropEffect = 'move'
                            setOverKey(c.key)
                          }}
                          onDragLeave={() =>
                            setOverKey((k) => (k === c.key ? null : k))
                          }
                          onDrop={(e) => {
                            e.preventDefault()
                            if (dragKey) reorder(dragKey, c.key)
                            setDragKey(null)
                            setOverKey(null)
                          }}
                          onDragEnd={() => {
                            setDragKey(null)
                            setOverKey(null)
                          }}
                          className={cn(
                            'cursor-grab whitespace-nowrap select-none active:cursor-grabbing',
                            dragKey === c.key && 'opacity-40',
                            overKey === c.key &&
                              'bg-[var(--x-wash)] shadow-[inset_2px_0_0_0_var(--x-accent)]',
                          )}
                        >
                          {c.name}
                        </Th>
                      )
                    })}
                  </LedgerHead>
                  <tbody>
                    {jobs.map((job) => (
                      <JobRow
                        key={job.job_id ?? job.url}
                        job={job}
                        columns={visible}
                        onOpen={() => setOpen(job)}
                      />
                    ))}
                    <ConnectionRows
                      list={list}
                      dense
                      cells={visible.map(() => 'text' as const)}
                    />
                  </tbody>
                </Ledger>
              </div>
              {/* The board's bar below carries the count at all times. */}
              <ConnectionFooter
                list={list}
                noun="jobs"
                empty={null}
                countedElsewhere
              />
            </>
          )}
        </div>
      </div>
      <FooterBar
        left={
          <span>
            {fmtInt(jobs.length)} shown
            {total > jobs.length ? ` of ${fmtInt(total)}` : ''}
          </span>
        }
        right={
          <span className="flex items-center gap-3">
            {/* Offered only when the API says the forms are open: an older
                API has no such field, and a switched-off one says false. */}
            {initial.accepts_feedback && (
              <Btn
                size="sm"
                variant="ghost"
                onClick={() =>
                  setFeedback({ kind: 'list', slug, name: initial.name })
                }
              >
                Send feedback
              </Btn>
            )}
            <ListsCredit credit={initial.credit} />
          </span>
        }
      />

      <JobDrawer
        slug={slug}
        job={open}
        onClose={() => setOpen(null)}
        onReport={setFeedback}
      />
      <FeedbackModal target={feedback} onClose={() => setFeedback(null)} />
    </>
  )
}

/** A text control that applies as it is typed: it keeps what was typed
 *  while the URL catches up, and takes the URL's value when the address
 *  moved for another reason (back, forward, a shared link). */
function useUrlText(urlValue: string, navigating: boolean) {
  const [value, setValue] = useState(urlValue)
  const requested = useRef(urlValue)
  useEffect(() => {
    if (!navigating && urlValue !== requested.current) {
      requested.current = urlValue
      setValue(urlValue)
    }
  }, [urlValue, navigating])
  const set = useCallback((v: string) => {
    requested.current = v
    setValue(v)
  }, [])
  return [value, set] as const
}

type Over = Record<string, string | string[]>

const PICK_LABELS: Record<
  (typeof PICK_PARAMS)[number],
  { label: string; placeholder: string; chip: (v: string) => string }
> = {
  place: {
    label: 'Location',
    placeholder: 'Any location',
    chip: (v) => `In ${placeLabel(v)}`,
  },
  not_place: {
    label: 'Exclude locations',
    placeholder: 'Exclude locations',
    chip: (v) => `Not in ${placeLabel(v)}`,
  },
  company: {
    label: 'Companies',
    placeholder: 'Any company',
    chip: (v) => `Company: ${v}`,
  },
  not_company: {
    label: 'Exclude companies',
    placeholder: 'Exclude companies',
    chip: (v) => `Not ${v}`,
  },
  sponsorship: {
    label: 'Sponsorship',
    placeholder: 'Any sponsorship',
    chip: (v) => `Sponsorship: ${requirementLabel('sponsorship', v)}`,
  },
  clearance: {
    label: 'Clearance',
    placeholder: 'Any clearance',
    chip: (v) => `Clearance: ${requirementLabel('clearance', v)}`,
  },
}

function requirementLabel(field: RequirementField, value: string): string {
  return (
    REQUIREMENT_VALUES[field].find((o) => o.value === value)?.label ?? value
  )
}

/** The view most people want from each: everything but the postings that
 *  say no, which keeps the many that say nothing. */
const REQUIREMENT_PRESETS: Record<
  RequirementField,
  { label: string; held: string; keep: string[] }
> = {
  sponsorship: {
    label: 'Hide "No sponsorship"',
    held: 'Hiding no sponsorship',
    keep: ['offered', 'unstated'],
  },
  clearance: {
    label: 'Hide clearance and citizenship',
    held: 'Hiding clearance roles',
    keep: ['none', 'unstated'],
  },
}

const csvOf = (v: string | null) =>
  (v ?? '')
    .split(',')
    .map((t) => t.trim())
    .filter(Boolean)

/** Every filter in the URL as a removable chip. The free-text location
 *  and the remote flag are no longer offered, but a link made with them
 *  still filters, so it still shows what it filters by. */
function activeFilters(
  params: URLSearchParams,
  onApply: (over: Over) => void,
): { key: string; label: string; onRemove: () => void }[] {
  const chips = []
  for (const key of PICK_PARAMS) {
    const values = params.getAll(key)
    for (const v of values)
      chips.push({
        key: `${key}:${v}`,
        label: PICK_LABELS[key].chip(v),
        onRemove: () => onApply({ [key]: values.filter((x) => x !== v) }),
      })
  }
  const terms = csvOf(params.get('terms'))
  for (const t of terms)
    chips.push({
      key: `terms:${t}`,
      label: `Terms: ${t}`,
      onRemove: () =>
        onApply({ terms: terms.filter((x) => x !== t).join(',') }),
    })
  const pay = params.get('min_comp')
  if (pay)
    chips.push({
      key: 'pay',
      label: `Pay reaches ${Number(pay).toLocaleString()} ${params.get('comp_currency') ?? ''} / ${params.get('comp_period') ?? ''}`,
      onRemove: () =>
        onApply({ min_comp: '', comp_currency: '', comp_period: '' }),
    })
  if (params.get('hide_restricted') === 'true')
    chips.push({
      key: 'restricted',
      label: 'Hiding restricted roles',
      onRemove: () => onApply({ hide_restricted: '' }),
    })
  const location = params.get('location')
  if (location)
    chips.push({
      key: 'location',
      label: `Location text: ${location}`,
      onRemove: () => onApply({ location: '' }),
    })
  if (params.get('remote'))
    chips.push({
      key: 'remote',
      label: params.get('remote') === 'true' ? 'Remote' : 'Not remote',
      onRemove: () => onApply({ remote: '' }),
    })
  return chips
}

/**
 * The list's filters, picked from what the list holds. Locations and
 * companies are the tracker's counted pick menus over the same normalized
 * places (a country pick holds its regions and cities), counted under every
 * other filter, so a menu never offers a value that would empty the list.
 */
function PublicFilters({
  params,
  facets,
  termOptions,
  discovery,
  navigating,
  onApply,
}: {
  params: URLSearchParams
  facets: PublicFacets | null
  termOptions: string[]
  /** The API applies pay and restriction filters (it sends matched_count). */
  discovery: boolean
  navigating: boolean
  onApply: (over: Over) => void
}) {
  const [minComp, setMinComp] = useUrlText(
    params.get('min_comp') ?? '',
    navigating,
  )
  const currency = params.get('comp_currency') ?? 'USD'
  const period = params.get('comp_period') ?? 'year'
  const pay = (over: Record<string, string>) => {
    const next = {
      min_comp: minComp,
      comp_currency: currency,
      comp_period: period,
      ...over,
    }
    onApply(
      next.min_comp
        ? next
        : { min_comp: '', comp_currency: '', comp_period: '' },
    )
  }
  const pick = (
    field: 'place' | 'company',
    counts: FacetValue[],
    label: string,
    anyText: string,
  ) => {
    const include = params.getAll(field)
    const exclude = params.getAll(`not_${field}`)
    const labelOf = field === 'place' ? placeLabel : (v: string) => v
    // A chosen pick the counts no longer hold stays listed at 0, so the
    // menu can still show and clear it.
    const options = [
      ...counts,
      ...[...include, ...exclude]
        .filter((v) => !counts.some((c) => c.value === v))
        .map((value) => ({ value, count: 0 })),
    ]
    return (
      <IncludeExcludeMenu
        key={field}
        label={label}
        anyText={anyText}
        include={include}
        exclude={exclude}
        labelOf={labelOf}
        onChange={(inc, exc) =>
          onApply({ [field]: inc, [`not_${field}`]: exc })
        }
        options={options.map((o) => ({
          value: o.value,
          label: `${labelOf(o.value)} (${o.count})`,
        }))}
      />
    )
  }
  // A small closed vocabulary, so every value is listed with its count and
  // nothing checked means no filter. The preset is the one-click view.
  const requirement = (field: RequirementField, counts: FacetValue[]) => {
    const values = params.getAll(field)
    const all = REQUIREMENT_VALUES[field].map((o) => o.value)
    const preset = REQUIREMENT_PRESETS[field]
    const presetHeld =
      values.length === preset.keep.length &&
      preset.keep.every((v) => values.includes(v))
    return (
      <MultiMenu
        key={field}
        values={values}
        onChange={(next) =>
          onApply({ [field]: next.length === all.length ? [] : next })
        }
        label={PICK_LABELS[field].label}
        placeholder={PICK_LABELS[field].placeholder}
        summary={presetHeld ? preset.held : undefined}
        searchable={false}
        presets={[{ label: preset.label, values: preset.keep }]}
        options={REQUIREMENT_VALUES[field].map((o) => ({
          value: o.value,
          label: `${o.label} (${counts.find((c) => c.value === o.value)?.count ?? 0})`,
        }))}
      />
    )
  }
  return (
    <>
      {facets && (
        <>
          {pick('place', facets.place, 'Location', 'Any location')}
          {pick('company', facets.company, 'Company', 'Any company')}
          {facets.sponsorship && requirement('sponsorship', facets.sponsorship)}
          {facets.clearance && requirement('clearance', facets.clearance)}
        </>
      )}
      {termOptions.length > 0 && (
        <MultiMenu
          values={csvOf(params.get('terms'))}
          onChange={(next) => onApply({ terms: next.join(',') })}
          label="Terms"
          placeholder="All terms"
          options={termOptions.map((t) => ({ value: t, label: t }))}
        />
      )}
      {discovery && (
        <>
          <span className="flex flex-wrap items-center gap-2">
            <Input
              aria-label="Pay range reaches"
              type="number"
              inputMode="numeric"
              min="0"
              max="100000000"
              step="any"
              placeholder="Pay reaches…"
              value={minComp}
              onChange={(e) => {
                setMinComp(e.target.value)
                pay({ min_comp: e.target.value })
              }}
              className="w-36"
            />
            <Menu
              label="Per"
              required
              value={period}
              onChange={(v) => v && pay({ comp_period: v })}
              options={['year', 'hour', 'month', 'week', 'day'].map(
                (value) => ({
                  value,
                  label: `per ${value}`,
                }),
              )}
            />
          </span>
        </>
      )}
    </>
  )
}
