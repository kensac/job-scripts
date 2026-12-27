'use client'

import { Fragment } from 'react'
import { ChevronRight } from 'lucide-react'
import {
  Band,
  BandSkeleton,
  Btn,
  ConfirmBtn,
  FooterBar,
  ListTail,
  Hint,
  Ledger,
  LedgerHead,
  ConnectionFooter,
  LoadState,
  Menu,
  Metric,
  Panel,
  Prose,
  quietLink,
  RowChevron,
  SwitchX,
  TableSkeleton,
  Tag,
  Td,
  Th,
  Toolbar,
  ToolbarRow,
  Tr,
} from '@/app/admin/ui/kit'
import { fmtDateTime, fmtInt, humanize } from '@/app/admin/lib/format'
import { ViewBar } from '../ui/views'
import { BundlesPanel } from './bundles-panel'
import { CadenceConfirm, CategoryOffConfirm } from './category-confirms'
import { PullProgress } from './pull-progress'
import {
  intervalLabel,
  intervalOptions,
  isRecent,
  lastPullOf,
  uniformInterval,
} from './source-ops'
import type { SourceLedger } from './use-source-ledger'

/** The Sources tab: pull progress, the catalog band, the catalog as a tree
 *  of board formats, and the bundles. */
export function SourcesTab({ ledger }: { ledger: SourceLedger }) {
  const {
    sources,
    loadFailed,
    sort,
    setSort,
    bundles,
    adminShape,
    busy,
    setEditing,
    setEditingArmedOff,
    pendingCadence,
    setPendingCadence,
    pendingOff,
    setPendingOff,
    search,
    setSearch,
    deepLinked,
    bundleFilter,
    stateFilter,
    kindFilter,
    selected,
    setSelected,
    ingestTasks,
    feedLive,
    toggleActive,
    setUrlFilters,
    setKindFilter,
    setBundleFilter,
    setStateFilter,
    switchCategory,
    applyCadence,
    kindMap,
    kinds,
    hasKinds,
    hasIntervals,
    hasLastNew,
    byName,
    visible,
    filtered,
    openKinds,
    setOpenKinds,
    toggleKind,
    treeWindow,
    colCount,
    bandCounts,
    toggleSelected,
  } = ledger
  return (
    <>
      <PullProgress ingestTasks={ingestTasks} feedLive={feedLive} />

      {!adminShape && sources !== null && (
        <Prose className="mb-3 text-xs">
          The admin source list is not deployed yet, so active flags cannot be
          edited here; descriptions and URLs still save.
        </Prose>
      )}

      {sources === null && !loadFailed && (
        <div className="mb-4">
          <BandSkeleton cols={4} />
        </div>
      )}

      {bandCounts !== null && sources !== null && sources.length > 0 && (
        <div className="mb-4">
          <Band cols={4}>
            <Metric label="Active" value={fmtInt(bandCounts.active)} />
            <Metric
              label="Pulled OK (24h)"
              value={fmtInt(bandCounts.pulledOk)}
            />
            <Metric
              label="Stale or failing"
              value={fmtInt(bandCounts.staleOrFailing)}
              danger={bandCounts.anyFailing}
            />
            <Metric label="Disabled" value={fmtInt(bandCounts.disabled)} />
          </Band>
        </div>
      )}

      {/* Bundles above the sources, not after them: the source list grows
          as it is scrolled, so a panel after it could not be reached. */}
      <BundlesPanel ledger={ledger} />

      <Panel flush>
        <Toolbar
          search={search}
          onSearch={setSearch}
          placeholder="Search name, company, description, url…"
        />
        <ViewBar
          surface="admin-sources"
          current={{
            kind: kindFilter ?? '',
            state: stateFilter ?? '',
            bundle: bundleFilter ?? '',
            q: search,
            sort: sort?.key ?? '',
            dir: sort?.dir ?? '',
          }}
          pristine={!deepLinked}
          builtins={[
            { label: 'On', params: { state: 'on' } },
            { label: 'Off', params: { state: 'off' } },
          ]}
          onApply={(p) => {
            setUrlFilters({
              kind: p.kind ?? null,
              state: p.state ?? null,
              bundle: p.bundle ?? null,
            })
            setSearch(p.q ?? '')
            setSort(
              p.sort
                ? { key: p.sort, dir: p.dir === 'asc' ? 'asc' : 'desc' }
                : null,
            )
          }}
        />
        <ToolbarRow>
          {bundles.length > 0 && (
            <Menu
              label="Bundle"
              placeholder="All bundles"
              value={bundleFilter}
              options={bundles.map((b) => ({ value: b.name, label: b.name }))}
              onChange={setBundleFilter}
            />
          )}
          <Menu
            label="State"
            placeholder="On and off"
            value={stateFilter}
            options={[
              { value: 'on', label: 'on' },
              { value: 'off', label: 'off' },
            ]}
            onChange={setStateFilter}
          />
          {kindFilter !== null && (
            <Tag tone="accent" onClick={() => setKindFilter(null)}>
              {humanize(kindFilter)} only · clear
            </Tag>
          )}
          <span className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-x-3 gap-y-1 text-right text-xs text-[var(--x-slate)] tabular-nums">
            {filtered && visible !== null && sources !== null && (
              <span>
                {fmtInt(visible.length)} of {fmtInt(sources.length)} match
              </span>
            )}
            {hasKinds && (
              <button
                type="button"
                className={quietLink}
                onClick={() =>
                  setOpenKinds(
                    openKinds.size >= kinds.length
                      ? new Set()
                      : new Set([...kinds.map(([k]) => k), 'other']),
                  )
                }
              >
                {openKinds.size >= kinds.length ? 'collapse all' : 'expand all'}
              </button>
            )}
          </span>
        </ToolbarRow>
        {loadFailed && (
          <div className="p-4">
            <LoadState state="error" noun="sources and source bundles" />
          </div>
        )}
        {!loadFailed && sources === null && <TableSkeleton rows={5} cols={6} />}
        {visible !== null && (
          <>
            <Ledger minW={1080}>
              <LedgerHead>
                {adminShape && (
                  <th className="w-10 px-3">
                    <input
                      type="checkbox"
                      aria-label="Select every visible source"
                      checked={
                        visible !== null &&
                        visible.length > 0 &&
                        visible.every((s) => selected.has(s.name))
                      }
                      onChange={() =>
                        setSelected((prev) => {
                          const all = visible ?? []
                          const every = all.every((s) => prev.has(s.name))
                          const next = new Set(prev)
                          for (const s of all) {
                            if (every) next.delete(s.name)
                            else next.add(s.name)
                          }
                          return next
                        })
                      }
                    />
                  </th>
                )}
                {adminShape && <td className="w-12 px-4" />}
                <Th sortKey="name" sort={sort} onSort={setSort}>
                  Source
                </Th>
                {hasKinds && (
                  // Sorting by format IS the grouped view of this table.
                  <Th sortKey="kind" sort={sort} onSort={setSort}>
                    Format
                  </Th>
                )}
                {hasIntervals && (
                  // Shown per row so a daily board reads as scheduled,
                  // not as one that has gone quiet.
                  <Th
                    right
                    sortKey="ingest_interval_hours"
                    sort={sort}
                    onSort={setSort}
                    defaultDir="desc"
                  >
                    Pull every
                  </Th>
                )}
                {hasLastNew && (
                  // The retire signal: a fetch can report green every
                  // hour while contributing nothing.
                  <Th
                    sortKey="last_new_posting_at"
                    sort={sort}
                    onSort={setSort}
                    defaultDir="desc"
                  >
                    Last new posting
                  </Th>
                )}
                <Th
                  right
                  sortKey="jobs"
                  sort={sort}
                  onSort={setSort}
                  defaultDir="desc"
                >
                  Jobs
                </Th>
                <Th
                  right
                  sortKey="subscribers"
                  sort={sort}
                  onSort={setSort}
                  defaultDir="desc"
                >
                  Subscribers
                </Th>
                <Th
                  sortKey="last_pull"
                  sort={sort}
                  onSort={setSort}
                  defaultDir="desc"
                >
                  Last pull
                </Th>
                <td className="w-8" />
              </LedgerHead>
              <tbody>
                {treeWindow.rows.map((item) => {
                  if (item.type === 'group') {
                    const k = kindMap.get(item.kind)
                    const shown = item.rows.length
                    return (
                      <Fragment key={`group:${item.kind}`}>
                        <tr className="border-b border-[var(--x-hair)] bg-[var(--x-wash)]">
                          <td colSpan={colCount} className="px-3 py-2">
                            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                              <button
                                type="button"
                                className="flex min-w-0 items-center gap-2 text-left"
                                aria-expanded={item.expanded}
                                onClick={() => toggleKind(item.kind)}
                              >
                                <ChevronRight
                                  className={`h-3.5 w-3.5 shrink-0 text-[var(--x-ash)] transition-transform ${item.expanded ? 'rotate-90' : ''}`}
                                  strokeWidth={1.5}
                                />
                                <span className="text-sm text-[var(--x-ink)]">
                                  {humanize(item.kind)}
                                </span>
                                <span className="text-xs text-[var(--x-slate)] tabular-nums">
                                  {k
                                    ? `${fmtInt(k.active)} of ${fmtInt(k.total)} active`
                                    : `${fmtInt(shown)} sources`}
                                  {filtered && k && shown !== k.total
                                    ? ` · ${fmtInt(shown)} match${shown === 1 ? '' : 'es'}`
                                    : ''}
                                </span>
                              </button>
                              {/* The format's cadence: one write for the whole
                                    format; "varies" with the majority cadence and
                                    the override count when boards differ. */}
                              {hasIntervals && k && (
                                <span className="flex items-center gap-1.5">
                                  <span className="text-xs text-[var(--x-ash)]">
                                    pull
                                  </span>
                                  <Menu
                                    required
                                    label="Pull every"
                                    placeholder={
                                      item.mode !== null
                                        ? `varies · mostly ${intervalLabel(item.mode)}, ${fmtInt(item.overrides)} override${item.overrides === 1 ? '' : 's'}`
                                        : 'varies'
                                    }
                                    value={
                                      uniformInterval(k.intervals) !== null
                                        ? String(uniformInterval(k.intervals))
                                        : null
                                    }
                                    options={intervalOptions(
                                      uniformInterval(k.intervals),
                                    )}
                                    onChange={(v) =>
                                      v !== null &&
                                      setPendingCadence({
                                        key: `kind:${item.kind}`,
                                        selector: { kind: item.kind },
                                        hours: Number(v),
                                        label: humanize(item.kind),
                                        count: k.active,
                                      })
                                    }
                                  />
                                </span>
                              )}
                              {/* The same two verbs, in the same words, as the
                                    tracker's bundles: All on is the constructive
                                    primary, All off confirms with the blast radius. */}
                              {k && (
                                <span className="ml-auto flex flex-wrap items-center gap-1.5">
                                  {k.active < k.total && (
                                    <ConfirmBtn
                                      variant="primary"
                                      size="sm"
                                      confirm={`Turn on ${fmtInt(k.total - k.active)} boards?`}
                                      disabled={busy}
                                      onConfirm={() =>
                                        switchCategory(
                                          { kind: item.kind },
                                          { active: true },
                                        )
                                      }
                                    >
                                      All on
                                    </ConfirmBtn>
                                  )}
                                  {k.active > 0 && (
                                    <Btn
                                      size="sm"
                                      disabled={busy}
                                      onClick={() =>
                                        setPendingOff({
                                          key: `kind:${item.kind}`,
                                          selector: { kind: item.kind },
                                          subscriptions: k.subscriptions,
                                          label: humanize(item.kind),
                                        })
                                      }
                                    >
                                      All off
                                    </Btn>
                                  )}
                                </span>
                              )}
                            </div>
                          </td>
                        </tr>
                        {(pendingCadence?.key === `kind:${item.kind}` ||
                          pendingOff?.key === `kind:${item.kind}`) && (
                          <tr className="border-b border-[var(--x-hair)]">
                            <td colSpan={colCount} className="px-4 pb-3">
                              {pendingCadence?.key === `kind:${item.kind}` && (
                                <CadenceConfirm
                                  pending={pendingCadence}
                                  busy={busy}
                                  onConfirm={() => applyCadence(pendingCadence)}
                                  onCancel={() => setPendingCadence(null)}
                                />
                              )}
                              {pendingOff?.key === `kind:${item.kind}` && (
                                <CategoryOffConfirm
                                  pending={pendingOff}
                                  busy={busy}
                                  onConfirm={() =>
                                    switchCategory(pendingOff.selector, {
                                      active: false,
                                    })
                                  }
                                  onCancel={() => setPendingOff(null)}
                                />
                              )}
                            </td>
                          </tr>
                        )}
                      </Fragment>
                    )
                  }
                  const s = item.s
                  const lp = lastPullOf(s)
                  const inFlight = s.task && (
                    <Tag tone={s.task.status === 'running' ? 'live' : 'quiet'}>
                      {s.task.status}
                    </Tag>
                  )
                  return (
                    <Tr
                      key={s.name}
                      onOpen={() => {
                        setEditingArmedOff(false)
                        setEditing(s)
                      }}
                    >
                      {adminShape && (
                        <Td
                          className="px-3"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <input
                            type="checkbox"
                            checked={selected.has(s.name)}
                            onChange={() => toggleSelected(s.name)}
                            aria-label={`Select source ${s.name}`}
                          />
                        </Td>
                      )}
                      {adminShape && (
                        <Td onClick={(e) => e.stopPropagation()}>
                          <SwitchX
                            aria-label={`Source ${s.name} active`}
                            checked={s.active ?? false}
                            onCheckedChange={(active) => {
                              if (!active && (s.subscribers ?? 0) > 0) {
                                // Confirm inside the drawer, where there
                                // is room to explain the consequence;
                                // ARMED, so the flip is not discarded.
                                setEditingArmedOff(true)
                                setEditing(s)
                                return
                              }
                              toggleActive(s, active)
                            }}
                          />
                        </Td>
                      )}
                      <Td mono className="text-[var(--x-ink)]">
                        <span className="group-hover:underline group-hover:decoration-[var(--x-smoke)] group-hover:underline-offset-4">
                          {s.name}
                        </span>
                      </Td>
                      {hasKinds && (
                        <Td className="text-xs text-[var(--x-slate)]">
                          {s.kind ? humanize(s.kind) : ''}
                        </Td>
                      )}
                      {hasIntervals && (
                        <Td
                          num
                          nowrap
                          className="text-xs text-[var(--x-slate)]"
                        >
                          {typeof s.ingest_interval_hours === 'number'
                            ? intervalLabel(s.ingest_interval_hours)
                            : ''}
                          {/* Differs from what most boards of this format
                                use: the override is the fact worth seeing. */}
                          {item.override && (
                            <span className="ml-1.5 inline-flex">
                              <Tag tone="neutral">override</Tag>
                            </span>
                          )}
                        </Td>
                      )}
                      {hasLastNew && (
                        <Td nowrap className="text-xs tabular-nums">
                          {s.last_new_posting_at ? (
                            <span className="text-[var(--x-slate)]">
                              {fmtDateTime(s.last_new_posting_at)}
                            </span>
                          ) : (
                            // NULL from an API that serves the field:
                            // this source has never contributed one.
                            <span className="text-[var(--x-ash)]">never</span>
                          )}
                        </Td>
                      )}
                      <Td num>{s.jobs !== undefined ? fmtInt(s.jobs) : ''}</Td>
                      <Td num>{s.subscribers ?? ''}</Td>
                      <Td nowrap>
                        {lp ? (
                          <span className="flex items-center gap-1.5">
                            {inFlight}
                            <Tag
                              tone={
                                lp.status === 'failed' &&
                                isRecent(lp.finished_at)
                                  ? 'danger'
                                  : 'quiet'
                              }
                            >
                              {lp.status}
                            </Tag>
                            <span className="text-xs text-[var(--x-slate)] tabular-nums">
                              {lp.finished_at
                                ? fmtDateTime(lp.finished_at)
                                : ''}
                            </span>
                            {lp.error && (
                              // The failure reason is the most
                              // load-bearing string on the page and it
                              // truncates; the full text needs a tap
                              // path, not a title attribute a phone
                              // cannot reach.
                              <span
                                onClick={(e) => e.stopPropagation()}
                                className="min-w-0"
                              >
                                <Hint text={lp.error}>
                                  <span
                                    className={
                                      isRecent(lp.finished_at)
                                        ? 'line-clamp-2 block min-w-[16rem] text-xs text-[var(--x-danger)]'
                                        : 'line-clamp-2 block min-w-[16rem] text-xs text-[var(--x-slate)]'
                                    }
                                  >
                                    {lp.error}
                                  </span>
                                </Hint>
                              </span>
                            )}
                          </span>
                        ) : (
                          inFlight
                        )}
                      </Td>
                      <RowChevron />
                    </Tr>
                  )
                })}
                {visible.length === 0 && (
                  <tr>
                    <Td colSpan={colCount} className="py-6">
                      <span className="text-sm text-[var(--x-ash)]">
                        {kindFilter
                          ? `No ${humanize(kindFilter)} sources match.`
                          : filtered
                            ? 'Nothing matches these filters.'
                            : 'No sources yet. Add one from the header.'}
                      </span>
                    </Td>
                  </tr>
                )}
              </tbody>
            </Ledger>
            {treeWindow.shown > 0 && (
              <ConnectionFooter list={treeWindow} noun="rows" empty={null} />
            )}
          </>
        )}

        {/* After the list but pinned to the viewport's bottom: the list
            grows as it is scrolled, so a bar that sat after it in the flow
            could not be reached. */}
        <ListTail>
          {/* Bulk verbs over the checked rows, through the same switch
                endpoint (names selector) with the same both-numbers toast.
                "Turn off these 12 dead workday boards" was 12 writes. */}
          {pendingOff?.key === 'names' && (
            <div className="border-t border-[var(--x-hair)] p-3">
              <CategoryOffConfirm
                pending={pendingOff}
                busy={busy}
                onConfirm={() =>
                  switchCategory(pendingOff.selector, { active: false })
                }
                onCancel={() => setPendingOff(null)}
              />
            </div>
          )}
          {selected.size > 0 && (
            <FooterBar
              left={
                <span className="flex flex-wrap items-center gap-2">
                  <span className="tabular-nums">
                    {fmtInt(selected.size)} selected
                  </span>
                  <ConfirmBtn
                    variant="ghost"
                    size="sm"
                    confirm={`Turn on ${fmtInt(selected.size)}?`}
                    disabled={busy}
                    onConfirm={() =>
                      switchCategory({ names: [...selected] }, { active: true })
                    }
                  >
                    Turn on
                  </ConfirmBtn>
                  <Btn
                    variant="ghost"
                    size="sm"
                    disabled={busy}
                    onClick={() =>
                      setPendingOff({
                        key: 'names',
                        selector: { names: [...selected] },
                        subscriptions: [...selected].reduce((n, name) => {
                          const s = byName.get(name)
                          return n + (s?.active ? (s.subscribers ?? 0) : 0)
                        }, 0),
                        label: 'selected',
                      })
                    }
                  >
                    Turn off
                  </Btn>
                  {hasIntervals && (
                    <span className="flex items-center gap-1.5">
                      <span className="text-[var(--x-ash)]">pull</span>
                      <Menu
                        required
                        label="Pull every"
                        placeholder="set cadence"
                        value={null}
                        options={intervalOptions(null)}
                        onChange={(v) =>
                          v !== null &&
                          setPendingCadence({
                            key: 'names',
                            selector: { names: [...selected] },
                            hours: Number(v),
                            label: 'selected',
                            count: selected.size,
                          })
                        }
                      />
                    </span>
                  )}
                  {pendingCadence?.key === 'names' && (
                    <CadenceConfirm
                      pending={pendingCadence}
                      busy={busy}
                      onConfirm={() => applyCadence(pendingCadence)}
                      onCancel={() => setPendingCadence(null)}
                    />
                  )}
                </span>
              }
              right={
                <Btn
                  variant="ghost"
                  size="sm"
                  onClick={() => setSelected(new Set())}
                >
                  Clear
                </Btn>
              }
            />
          )}
        </ListTail>
      </Panel>
    </>
  )
}
