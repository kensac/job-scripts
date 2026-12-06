'use client'

import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { Sankey } from 'recharts'
import type { LinkProps, NodeProps } from 'recharts/types/chart/Sankey'
import {
  Band,
  EmptyText,
  Ledger,
  LedgerHead,
  LoadState,
  Menu,
  Metric,
  Notice,
  PageHeader,
  Panel,
  PanelHead,
  Tag,
  Td,
  Th,
  Tr,
} from '@/app/admin/ui/kit'
import { fmtInt } from '@/app/admin/lib/format'
import { useJsonResource } from '@/app/admin/lib/use-json-resource'
import { BASE_PATH } from '@/lib/base-path'

/**
 * Where postings go: the intake (sources, pulls, listings) over a window,
 * then one board's gates as a flow. Every posting the board's sources
 * brought in stops at the first gate it fails, in the pipeline's order, so
 * the ribbons peeling off the spine are what each gate cost the board.
 * Counts come from GET /admin/data-flow, which runs the pipeline's own
 * predicates again (api/routers/admin/data_flow.py).
 */

type Sample = {
  job_id: number
  title: string
  company: string
  source: string
  why: string | null
}
type StageCount = {
  stage: string
  kind: 'pass' | 'drop' | 'wait'
  label: string
  count: number
  samples: Sample[]
}
type BoardFlow = {
  id: number
  name: string
  model: string
  title_gate: string | null
  title_screen: string | null
  sources: number
  entered: number
  stages: StageCount[]
  /** A person's enabled filters; null for a managed board. */
  filters: number | null
}
type Intake = {
  sources_on: number
  sources_off: number
  pulls_done: number
  pulls_failed: number
  pulls_deferred_now: number
  listings_fetched: number
  listings_admitted: number
  listings_title_pattern_matched: number
  new_postings: number
  retired: number
  budgets: {
    egress_group: string
    host: string
    ok: number
    refused: number
    pace_seconds: number
  }[]
}
type DataFlow = {
  hours: number
  intake: Intake
  users: { id: number; name: string; filters: number; listed: number }[]
  boards: { id: number; name: string; published: boolean; listed: number }[]
  /** The managed board or the person picked. */
  board: BoardFlow | null
}

const WINDOWS = [
  { value: '24', label: 'Last 24 hours' },
  { value: '168', label: 'Last 7 days' },
  { value: '720', label: 'Last 30 days' },
]

/** The spine, in pipeline order: each step is what survived the stages
 *  listed under it. The last step's survivors are the board. */
const SPINE: { key: string; label: string; drops: string[] }[] = [
  { key: 'entered', label: 'Brought in', drops: [] },
  { key: 'available', label: 'Still listed', drops: ['retired'] },
  {
    key: 'criteria',
    label: 'Inside criteria',
    drops: [
      'criteria_posted_after',
      'criteria_max_age',
      'criteria_excluded_locations',
      'criteria_included_locations',
      'criteria_terms',
    ],
  },
  {
    key: 'gated',
    label: 'Past title gates',
    drops: ['title_gate', 'title_screen'],
  },
  {
    key: 'open',
    label: 'Verified open',
    drops: ['awaiting_open_check', 'closed'],
  },
  {
    key: 'clear',
    label: 'Clear to show',
    drops: ['awaiting_clearance_check', 'restricted'],
  },
  { key: 'judged', label: 'Judged', drops: ['not_judged'] },
  { key: 'kept', label: 'Kept by the model', drops: ['rejected'] },
  { key: 'listed', label: 'On the board', drops: ['kept_not_listed'] },
]

const SHORT: Record<string, string> = {
  retired: 'Retired',
  criteria_posted_after: 'Posted too early',
  criteria_max_age: 'Too old',
  criteria_excluded_locations: 'Excluded location',
  criteria_included_locations: 'Outside locations',
  criteria_terms: 'No included term',
  title_gate: 'Title gate',
  title_screen: 'Title screen',
  awaiting_open_check: 'Not verified yet',
  closed: 'Closed',
  awaiting_clearance_check: 'Clearance pending',
  restricted: 'Restricted',
  not_judged: 'Not judged yet',
  rejected: 'Rejected',
  kept_not_listed: 'Joining next projection',
}

type FlowNode = {
  name: string
  count: number
  tone: 'spine' | 'drop' | 'wait' | 'listed'
  stage?: StageCount
  spine?: number
  /** The spine count this node left from, for its drop-off share. */
  from?: number
}

function buildFlow(board: BoardFlow, compressed: boolean) {
  const byStage = new Map(board.stages.map((s) => [s.stage, s]))
  const count = (stage: string) => byStage.get(stage)?.count ?? 0
  const weight = (n: number) => (compressed ? Math.sqrt(n) : n)
  // Real counts down the spine; widths from the leaves up, so a compressed
  // scale still conserves flow at every node.
  const real: number[] = []
  SPINE.forEach((step, i) =>
    real.push(
      i === 0
        ? board.entered
        : real[i - 1] - step.drops.reduce((sum, d) => sum + count(d), 0),
    ),
  )
  const width: number[] = new Array(SPINE.length).fill(0)
  width[SPINE.length - 1] = weight(real[SPINE.length - 1])
  for (let i = SPINE.length - 2; i >= 0; i--)
    width[i] =
      width[i + 1] +
      SPINE[i + 1].drops.reduce((sum, d) => sum + weight(count(d)), 0)

  const nodes: FlowNode[] = SPINE.map((step, i) => ({
    name: step.label,
    count: real[i],
    tone: i === SPINE.length - 1 ? 'listed' : 'spine',
    spine: i,
    from: i > 0 ? real[i - 1] : undefined,
    stage: i === SPINE.length - 1 ? byStage.get('listed') : undefined,
  }))
  const links: { source: number; target: number; value: number }[] = []
  SPINE.forEach((step, i) => {
    if (i === 0) return
    if (width[i] > 0) links.push({ source: i - 1, target: i, value: width[i] })
    for (const d of step.drops) {
      const stage = byStage.get(d)
      if (!stage || stage.count === 0) continue
      nodes.push({
        name: SHORT[d] ?? stage.label,
        count: stage.count,
        tone: stage.kind === 'wait' ? 'wait' : 'drop',
        stage,
        from: real[i - 1],
      })
      links.push({
        source: i - 1,
        target: nodes.length - 1,
        value: weight(stage.count),
      })
    }
  })
  return { nodes, links }
}

const TONE: Record<FlowNode['tone'], string> = {
  spine: 'var(--x-series-1)',
  listed: 'var(--x-good)',
  wait: 'var(--x-series-2)',
  drop: 'var(--x-rule)',
}

const pct = (part: number, whole: number) =>
  whole > 0
    ? `${((100 * part) / whole).toFixed(part / whole < 0.01 ? 2 : 1)}%`
    : '-'

function useWidth() {
  const ref = useRef<HTMLDivElement>(null)
  const [width, setWidth] = useState(0)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    const observer = new ResizeObserver(([entry]) =>
      setWidth(Math.round(entry.contentRect.width)),
    )
    observer.observe(el)
    return () => observer.disconnect()
  }, [])
  return [ref, width] as const
}

function FlowChart({
  board,
  compressed,
  selected,
  onSelect,
}: {
  board: BoardFlow
  compressed: boolean
  selected: number | null
  onSelect: (index: number) => void
}) {
  const [ref, measured] = useWidth()
  const data = useMemo(() => buildFlow(board, compressed), [board, compressed])
  // Below this the columns' labels collide; the chart scrolls instead.
  const width = Math.max(measured, 1100)
  const height = 460

  const node = (props: NodeProps) => {
    const n = props.payload as unknown as FlowNode
    const active = selected === props.index
    const right = props.x + props.width + 6
    return (
      <g
        onClick={() => onSelect(props.index)}
        onKeyDown={(e) => {
          if (e.key !== 'Enter' && e.key !== ' ') return
          e.preventDefault()
          onSelect(props.index)
        }}
        tabIndex={0}
        className="cursor-pointer outline-none focus-visible:[&>rect]:stroke-[var(--x-ink)]"
        role="button"
        aria-pressed={active}
        aria-label={`${n.name}: ${fmtInt(n.count)}`}
      >
        <rect
          x={props.x}
          y={props.y}
          width={props.width}
          height={Math.max(props.height, 2)}
          rx={2}
          fill={TONE[n.tone]}
          stroke={active ? 'var(--x-ink)' : 'none'}
          strokeWidth={2}
        />
        <text
          x={right}
          y={props.y + props.height / 2 - 2}
          className="fill-[var(--x-ink)] text-[12px]"
          dominantBaseline="middle"
        >
          {n.name}
        </text>
        <text
          x={right}
          y={props.y + props.height / 2 + 12}
          className="fill-[var(--x-slate)] text-[11px] tabular-nums"
          dominantBaseline="middle"
        >
          {fmtInt(n.count)}
          {n.from !== undefined ? ` · ${pct(n.count, n.from)}` : ''}
        </text>
      </g>
    )
  }

  const link = (props: LinkProps) => {
    const target = props.payload.target as unknown as FlowNode
    const d = `M${props.sourceX},${props.sourceY} C${props.sourceControlX},${props.sourceY} ${props.targetControlX},${props.targetY} ${props.targetX},${props.targetY}`
    const color = TONE[target.tone === 'listed' ? 'spine' : target.tone]
    return (
      <g>
        <path
          d={d}
          fill="none"
          stroke={color}
          strokeOpacity={target.tone === 'drop' ? 0.22 : 0.32}
          strokeWidth={Math.max(props.linkWidth, 1)}
        />
        {/* The flow itself: a dash train moving along the ribbon. */}
        <path
          d={d}
          fill="none"
          stroke={color}
          strokeOpacity={0.55}
          strokeWidth={Math.max(Math.min(props.linkWidth, 3), 1)}
          strokeDasharray="2 18"
          className="data-flow-dash"
        />
      </g>
    )
  }

  return (
    <div ref={ref} className="overflow-x-auto">
      <style>{`
        .data-flow-dash { animation: data-flow-move 1.6s linear infinite; }
        @keyframes data-flow-move { to { stroke-dashoffset: -40; } }
        @media (prefers-reduced-motion: reduce) { .data-flow-dash { animation: none; } }
      `}</style>
      {measured > 0 && (
        <Sankey
          key={`${board.id}-${compressed}`}
          width={width}
          height={height}
          data={data}
          node={node}
          link={link}
          nodeWidth={10}
          nodePadding={26}
          linkCurvature={0.5}
          iterations={0}
          margin={{ top: 16, right: 150, bottom: 16, left: 8 }}
        />
      )}
    </div>
  )
}

function StageDetail({ node }: { node: FlowNode }) {
  const step = node.spine !== undefined ? SPINE[node.spine] : null
  return (
    <Panel flush>
      <PanelHead
        flush
        title={`${node.name}: ${fmtInt(node.count)}`}
        description={
          node.stage?.label ??
          (step && node.spine === 0
            ? 'Postings the board’s sources brought in during the window.'
            : `What got past every gate up to here.`)
        }
        actions={
          node.from !== undefined ? (
            <Tag tone="quiet">
              {pct(node.count, node.from)} of the step before
            </Tag>
          ) : undefined
        }
      />
      {node.stage && node.stage.samples.length > 0 ? (
        <Ledger minW={640}>
          <LedgerHead>
            <Th>Role</Th>
            <Th>Company</Th>
            <Th>Source</Th>
            <Th>Why</Th>
          </LedgerHead>
          <tbody>
            {node.stage.samples.map((s) => (
              <Tr key={s.job_id} dense>
                <Td className="text-[var(--x-ink)]">{s.title}</Td>
                <Td>{s.company}</Td>
                <Td mono className="text-xs">
                  {s.source}
                </Td>
                <Td className="min-w-[16rem] text-xs text-[var(--x-slate)]">
                  {s.why ?? ''}
                </Td>
              </Tr>
            ))}
          </tbody>
        </Ledger>
      ) : (
        <EmptyText>
          {node.stage
            ? 'No postings here in this window.'
            : 'Pick a ribbon’s end to see sample postings and why they stopped.'}
        </EmptyText>
      )}
    </Panel>
  )
}

function IntakeBand({ intake, hours }: { intake: Intake; hours: number }) {
  const window = WINDOWS.find((w) => w.value === String(hours))?.label
  return (
    <Band cols={6}>
      <Metric
        label="Sources on"
        value={fmtInt(intake.sources_on)}
        caption={`${fmtInt(intake.sources_off)} switched off`}
      />
      <Metric
        label="Pulls"
        value={fmtInt(intake.pulls_done)}
        caption={`${fmtInt(intake.pulls_failed)} failed · ${fmtInt(intake.pulls_deferred_now)} deferred now`}
        danger={intake.pulls_failed > intake.pulls_done * 0.05}
      />
      <Metric
        label="Listings read"
        value={fmtInt(intake.listings_fetched)}
        caption={`${pct(intake.listings_title_pattern_matched, intake.listings_fetched)} match a source title pattern`}
      />
      <Metric
        label="New postings"
        value={fmtInt(intake.new_postings)}
        caption={window}
      />
      <Metric
        label="Retired"
        value={fmtInt(intake.retired)}
        caption="No longer listed"
      />
      <Metric
        label="Refused by hosts"
        value={fmtInt(intake.budgets.reduce((s, b) => s + b.refused, 0))}
        caption={
          intake.budgets[0]
            ? `Most: ${intake.budgets[0].host} (${intake.budgets[0].egress_group})`
            : 'None'
        }
      />
    </Band>
  )
}

export default function DataFlowPage() {
  const router = useRouter()
  const pathname = usePathname()
  const params = useSearchParams()
  const hours = params.get('hours') ?? '168'
  const boardParam = params.get('board')
  const [compressed, setCompressed] = useState(true)
  const [selected, setSelected] = useState<number | null>(null)

  const set = useCallback(
    (key: string, value: string | null) => {
      const next = new URLSearchParams(params)
      if (value) next.set(key, value)
      else next.delete(key)
      setSelected(null)
      router.replace(`${pathname}?${next}`, { scroll: false })
    },
    [params, pathname, router, setSelected],
  )

  // `board` is a managed board's id, or u:<id> for a person. The lists
  // arrive with any answer; until one names a flow the page asks for the
  // intake alone, then picks the first person with a filter: the product is
  // for people, the public boards come second.
  const userId = boardParam?.startsWith('u:') ? boardParam.slice(2) : null
  const target = userId
    ? `&user_id=${encodeURIComponent(userId)}`
    : boardParam && boardParam !== 'all'
      ? `&board_id=${encodeURIComponent(boardParam)}`
      : ''
  const url = `${BASE_PATH}/admin/api/data-flow?hours=${hours}${target}`
  const parse = useCallback((payload: unknown) => payload as DataFlow, [])
  const { data, loading, error } = useJsonResource(url, parse, 0)
  useEffect(() => {
    if (boardParam === null && data) {
      const person = data.users.find((u) => u.filters > 0)
      const board = data.boards.find((b) => b.published) ?? data.boards[0]
      if (person) set('board', `u:${person.id}`)
      else if (board) set('board', String(board.id))
    }
  }, [boardParam, data, set])

  const flow = data?.board ? buildFlow(data.board, compressed) : null
  const node = flow && selected !== null ? flow.nodes[selected] : null

  return (
    <div className="space-y-4">
      <PageHeader
        title="Data flow"
        description="Where postings go: from the sources, through each gate, onto a board. Counts are recounted at most every 15 minutes."
      />
      <div className="flex flex-wrap items-center gap-2">
        <Menu
          label="Window"
          required
          value={hours}
          onChange={(v) => v && set('hours', v)}
          options={WINDOWS}
        />
        <Menu
          label="Board"
          required
          value={boardParam ?? null}
          onChange={(v) => v && set('board', v)}
          placeholder="Board"
          options={[
            ...(data?.users ?? []).map((u) => ({
              value: `u:${u.id}`,
              label: `${u.name}’s board${u.filters ? '' : ' (no filter)'}`,
            })),
            { value: 'all', label: 'All boards' },
            ...(data?.boards ?? []).map((b) => ({
              value: String(b.id),
              label: b.published ? b.name : `${b.name} (unpublished)`,
            })),
          ]}
        />
        <label className="flex min-h-9 items-center gap-2 text-xs text-[var(--x-slate)]">
          <input
            type="checkbox"
            checked={compressed}
            onChange={(e) => setCompressed(e.target.checked)}
          />
          Compress widths (square root), so small stages stay visible
        </label>
      </div>

      {error && <LoadState state="error" noun="data flow" />}
      {loading && (
        <Notice tone="quiet">
          Counting. A board’s 30 days takes up to a minute the first time; after
          that the counts are served from the last count.
        </Notice>
      )}
      {data && <IntakeBand intake={data.intake} hours={data.hours} />}

      {data?.board && (
        <Panel flush>
          <PanelHead
            flush
            title={
              data.board.filters === null
                ? data.board.name
                : `${data.board.name}’s board`
            }
            description={`${fmtInt(data.board.entered)} postings from ${fmtInt(data.board.sources)} ${data.board.filters === null ? 'sources' : 'followed sources'} · judged by ${data.board.model}${data.board.filters === 0 ? ' · no filter, every posting that clears the checks is shown' : ''}${data.board.title_gate ? ` · title gate ${data.board.title_gate}` : ''}${data.board.title_screen ? ` · title screen ${data.board.title_screen}` : ''}`}
          />
          <FlowChart
            board={data.board}
            compressed={compressed}
            selected={selected}
            onSelect={setSelected}
          />
        </Panel>
      )}
      {node && <StageDetail node={node} />}

      {data && boardParam === 'all' && (
        <Panel flush>
          <PanelHead
            flush
            title="Boards"
            description="Pick one to see its gates."
          />
          <Ledger minW={480}>
            <LedgerHead>
              <Th>Board</Th>
              <Th right>Listed now</Th>
            </LedgerHead>
            <tbody>
              {data.boards.map((b) => (
                <Tr
                  key={b.id}
                  onOpen={() => set('board', String(b.id))}
                  label={`Show ${b.name}'s gates`}
                >
                  <Td className="text-[var(--x-ink)]">
                    {b.name}{' '}
                    {!b.published && <Tag tone="quiet">unpublished</Tag>}
                  </Td>
                  <Td num>{fmtInt(b.listed)}</Td>
                </Tr>
              ))}
            </tbody>
          </Ledger>
        </Panel>
      )}
    </div>
  )
}
