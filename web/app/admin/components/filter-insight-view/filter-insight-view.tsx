'use client'

import { useMemo, useState } from 'react'
import {
  Band,
  Drawer,
  EmptyText,
  Hint,
  Metric,
  Notice,
  Panel,
  PanelHead,
  Signal,
  type SortState,
} from '../../ui/kit'
import { fmtDay, fmtInt, fmtPct } from '../../lib/format'
import type { FilterInsights } from '../../lib/api'
import { VersionDetail } from './version-detail'
import { identityOf } from './version-reads'
import { VersionTable } from './version-table'

/**
 * Why the filters reject, as the model's own stated rationales.
 *
 * Everything here is a fact ABOUT THE MODEL, never about the jobs: a
 * rejection reason is the rationale a model emitted, which is what makes it
 * useful for debugging a filter and what makes it inadmissible as a claim
 * about an employer. Counts render plainly because counts of rationales are
 * facts; the hedge appears only where the page paraphrases what a rationale
 * would imply about the world.
 */
export function FilterInsightView({
  data,
  selected,
  onSelect,
}: {
  data: FilterInsights
  selected: string | null
  onSelect: (hash: string | null) => void
}) {
  const rows = data.prompt_versions
  // Ordered by recency, NOT by the worst absent-data share, even though
  // that share is what the page is about. Nine of ten filters are disabled
  // and their verdicts outlive them, so ranking by severity leads with a
  // retired prompt version most of the time: an admin is pointed at a
  // misfire that cannot fire, which costs more attention than pointing at
  // nothing. Recency is the honest proxy available today, and it sharpens
  // by itself as reasons resume (API #184) and live versions pull ahead.
  // Sorting by absent share is one header click away for anyone who wants
  // the severity ranking deliberately.
  const [sort, setSort] = useState<SortState | null>({
    key: 'last_seen',
    dir: 'desc',
  })

  const totals = useMemo(() => {
    let evaluated = 0
    let rejected = 0
    let labels = 0
    let absent: number | null = null
    // The window is what was ASKED for; this is what the data actually
    // covers. They part company as soon as reasons stop being recorded,
    // and then a wider window silently returns the same rows. Computed
    // rather than written down so it follows the corpus instead of going
    // stale the way a hardcoded date would.
    let from: number | null = null
    let to: number | null = null
    for (const r of rows) {
      const f = r.first_seen ? Date.parse(r.first_seen) : NaN
      const t2 = r.last_seen ? Date.parse(r.last_seen) : NaN
      if (!Number.isNaN(f)) from = from === null ? f : Math.min(from, f)
      if (!Number.isNaN(t2)) to = to === null ? t2 : Math.max(to, t2)
      evaluated += r.totals.evaluated
      rejected += r.totals.rejected
      labels +=
        r.groups.reduce((s, g) => s + g.decisions, 0) + r.ungrouped.decisions
      const em = r.totals.evidence_missing_decisions
      if (em !== null) absent = (absent ?? 0) + em
    }
    // Whole days between the newest reasoned decision and now. Reported
    // only when it is large enough not to be a rounding artefact of the
    // reader's clock.
    const staleDays =
      to === null ? null : Math.floor((Date.now() - to) / 86_400_000)
    return { evaluated, rejected, labels, absent, from, to, staleDays }
  }, [rows])

  if (rows.length === 0) {
    return <EmptyText>No AI decisions in this window.</EmptyText>
  }

  // Selection means the drawer is open, so there is deliberately no
  // fallback: nothing selected shows the ledger alone rather than opening
  // on a row the reader did not choose.
  const current = rows.find((r) => r.prompt_hash === selected) ?? null
  // A ?hash= that resolves to no row in this window is a followed link
  // that silently opened nothing; say where the record went instead.
  const linkUnresolved = selected !== null && current === null

  return (
    <div className="space-y-4">
      {linkUnresolved && (
        <Notice tone="quiet">
          The linked filter version has no decisions in this window; try a
          longer window from the selector above.
        </Notice>
      )}
      {/* The totals as a band of figures, one fact per slot, with the
          window and the method behind each figure's caption. Three stacked
          Signals in a capped panel read as a paragraph nobody finished. */}
      <Band>
        <Metric
          label="Prompt versions"
          value={fmtInt(rows.length)}
          caption="one row per prompt, not per filter"
        />
        <Metric
          label="Decisions"
          value={fmtInt(totals.evaluated)}
          caption={
            totals.from !== null && totals.to !== null
              ? `${fmtDay(new Date(totals.from).toISOString())} to ${fmtDay(new Date(totals.to).toISOString())}`
              : undefined
          }
        />
        <Metric
          label="Rejected"
          value={fmtInt(totals.rejected)}
          caption={
            totals.evaluated > 0
              ? `${fmtPct(totals.rejected, totals.evaluated)} of decisions`
              : undefined
          }
        />
        {totals.absent !== null && (
          <Metric
            label="Evidence-missing"
            value={fmtInt(totals.absent)}
            caption={
              <Hint text="A phrase match over the model's own prose: the stated reason used evidence-missing language, so the model decided on data a posting did not supply rather than on data that fell short.">
                of the rejections, by the model&rsquo;s own wording
              </Hint>
            }
          />
        )}
      </Band>
      {/* A window wider than the data is the failure this page would
          otherwise hide: it would keep answering, with the same rows, and
          read as current. */}
      {totals.staleDays !== null && totals.staleDays >= 2 && (
        <Signal>
          Nothing in the last {fmtInt(totals.staleDays)} days carries a reason,
          so this describes decisions up to{' '}
          {fmtDay(new Date(totals.to as number).toISOString())} rather than what
          the filters are doing now, and a wider window adds no rows.
        </Signal>
      )}

      {/* The ledger takes the full width and the detail opens in a drawer.
          A second column spent the width badly: it squeezed the table into
          half a screen so its own columns had to scroll, and left the
          detail in a narrow strip of prose. */}
      <Panel flush>
        <PanelHead
          flush
          title="Prompt versions"
          description="One row per prompt, not per filter: a name has outlived several of its prompts."
        />
        <VersionTable
          rows={rows}
          selected={current?.prompt_hash ?? null}
          onSelect={onSelect}
          sort={sort}
          onSort={setSort}
        />
      </Panel>

      <Drawer
        open={current !== null}
        onClose={() => onSelect(null)}
        title={
          current && (
            <div className="min-w-0">
              <div className="truncate text-sm text-[var(--x-ink)]">
                {identityOf(current)}
              </div>
              <div className="truncate font-mono text-[11px] text-[var(--x-ash)]">
                {current.prompt_hash}
              </div>
            </div>
          )
        }
      >
        {current && (
          <VersionDetail
            v={current}
            criterion={data.evidence_missing_criterion}
            selection={data.examples_selection}
            minDecisions={data.min_decisions}
          />
        )}
      </Drawer>
    </div>
  )
}
