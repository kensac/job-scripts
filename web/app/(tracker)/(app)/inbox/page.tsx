'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { usePathname, useRouter, useSearchParams } from 'next/navigation'
import { toast } from 'sonner'
import {
  ConnectionFooter,
  ConnectionRows,
  Ledger,
  LedgerHead,
  ListRequestError,
  PageHeader,
  Panel,
  RefreshButton,
  Signal,
  SubLine,
  Skeleton,
  TabRow,
  Tag,
  Td,
  Th,
  ToolbarRow,
  useConnection,
} from '@/app/admin/ui/kit'
import {
  offsetConnection,
  offsetFromCursor,
  type Connection,
} from '@/app/admin/lib/connection'
import { fmtDateTime, fmtInt, humanize } from '@/app/admin/lib/format'
import {
  listResolveHistory,
  listResolveQueue,
  resolveItem,
} from '@/lib/jobs/tracker/client'
import { TrackerApiError } from '@/lib/jobs/tracker/types'
import type {
  ResolveChoice,
  ResolveDecision,
  ResolveItem,
} from '@/lib/jobs/tracker/types'
import { ResolveItemRow } from '@/app/(tracker)/components/resolve-item-card'
import { ResolveContextDrawer } from '@/app/(tracker)/components/resolve-context-drawer'
import { ViewBar } from '@/app/admin/ui/views'
import { trackerViewStore } from '@/lib/jobs/tracker/views'

/**
 * A tracker read, with its refusal in the kit's terms: the connection
 * list renders a 404 as "not deployed yet" (these routes do not exist
 * until the fleet rolls) and anything else as the server's sentence with
 * Retry, never as an empty queue.
 */
async function trackerRead<T>(read: () => Promise<T>): Promise<T> {
  try {
    return await read()
  } catch (e) {
    if (e instanceof TrackerApiError)
      throw new ListRequestError(e.message, e.status)
    throw e
  }
}

/** `/user/resolve/queue` as a connection, with its counts beside it. */
interface QueueConnection extends Connection<ResolveItem> {
  by_rank: Record<string, number>
  by_kind: Record<string, number>
}

/**
 * What a decision actually did, in the server's own terms.
 *
 * `board_updated: false` is the case that matters: most applications have
 * no board row, so accepting a status proposal on one records the answer
 * and moves nothing. Saying "moved to Rejected" there was a real bug on
 * the old endpoint, and re-inventing the claim in the toast would undo
 * the fix just as thoroughly as re-inventing it on the server.
 */
function reportOutcome(res: {
  board_updated?: boolean
  board_status?: string
  reason?: string
}) {
  if (res.board_updated === false) {
    toast.success(
      res.reason ?? 'Decision recorded. Nothing moved on your board.',
    )
    return
  }
  if (res.board_updated && res.board_status) {
    toast.success(
      `Recorded, and your board now shows ${humanize(res.board_status)}.`,
    )
    return
  }
  toast.success('Decision recorded.')
}

/** The queue half: everything still waiting on a person. */
/**
 * A tab's refresh, lifted to the page header: the list below it grows as
 * it is scrolled, so a control after it cannot be reached.
 */
interface ListControls {
  refresh: () => void
  refreshing: boolean
}

function WaitingTab({
  onTotal,
  onControls,
}: {
  onTotal: (n: number | null) => void
  onControls: (controls: ListControls) => void
}) {
  const router = useRouter()
  const pathname = usePathname()
  const params = useSearchParams()
  // The kind filter lives in the URL so a view of "just the proposals" is
  // shareable and survives a reload.
  const kind = params.get('kind')
  const [deepLinked] = useState(() => params.has('kind'))
  // Which item's context drawer is open lives there too, like the pipeline
  // page's ?id. Best effort on a deep link: the queue has no fetch-by-id,
  // so the drawer opens only once the item's page of the list has loaded.
  const openId = params.get('open')

  const [total, setTotal] = useState<number | null>(null)
  const [byRank, setByRank] = useState<Record<string, number>>({})
  const [byKind, setByKind] = useState<Record<string, number>>({})

  /**
   * The chips describe the WHOLE population, not the response in hand.
   *
   * `by_kind` is counted over whatever was asked for, so a filtered
   * response carries exactly one key. Storing that would collapse the chip
   * row to the kind already selected and take the way back to "Everything"
   * with it, which is a filter you cannot undo. So a filtered response only
   * seeds the chips when nothing has been learned yet (a deep link
   * straight to ?kind=), and never overwrites the unfiltered picture.
   */
  const rememberKinds = useCallback(
    (fresh: Record<string, number>, filtered: boolean) =>
      setByKind((prev) =>
        filtered && Object.keys(prev).length > 0 ? prev : fresh,
      ),
    [],
  )

  /**
   * The population total, kept for the "Everything" chip.
   *
   * `total` follows the current filter, so labelling that chip with it
   * said "Everything 1,159" while filtered to a kind that has 1,159 of
   * 9,609. Null until an unfiltered response has been seen, which is the
   * case on a deep link straight to ?kind=, and the chip then carries no
   * count rather than a borrowed one.
   */
  const [populationTotal, setPopulationTotal] = useState<number | null>(null)
  const [busyId, setBusyId] = useState<string | null>(null)
  const [itemErrors, setItemErrors] = useState<Record<string, string>>({})
  /** An answer changed more than its own row, so the list below is stale. */
  const [spilled, setSpilled] = useState(false)

  // Answered rows leave the list in place, and they leave the server's
  // queue too, so the next page starts at the number of rows still loaded,
  // not at the offset the last page's cursor named: that one counted rows
  // since answered, and reading from it would skip as many undecided ones.
  const loaded = useRef(0)
  const list = useConnection<ResolveItem, QueueConnection>({
    query: kind ?? '',
    nodeKey: (i) => i.id,
    fetchPage: (after, first) => {
      const offset = after === null ? 0 : loaded.current
      return trackerRead(() =>
        listResolveQueue({
          limit: first,
          offset,
          kinds: kind ? [kind] : undefined,
        }),
      ).then((d) => ({
        ...offsetConnection(
          d.items,
          offset,
          d.items.length > 0 && offset + d.items.length < d.total,
          d.total,
        ),
        by_rank: d.by_rank,
        by_kind: d.by_kind,
      }))
    },
  })
  const items = list.nodes
  useEffect(() => {
    loaded.current = list.switching ? 0 : items.length
  }, [items, list.switching])

  // Each answer from the server is the new picture; kept through a load
  // (the next page, a kind flip) rather than dropped and re-added.
  const page = list.page
  useEffect(() => {
    if (!page) return
    const n = page.total_count ?? null
    setTotal(n)
    onTotal(n)
    setByRank(page.by_rank)
    rememberKinds(page.by_kind, kind !== null)
    if (kind === null) setPopulationTotal(n)
  }, [page, kind, onTotal, rememberKinds])

  const { refresh: refreshList, refreshing } = list
  const refresh = useCallback(() => {
    setSpilled(false)
    refreshList()
  }, [refreshList])
  useEffect(() => {
    onControls({ refresh, refreshing })
  }, [onControls, refresh, refreshing])

  const setKind = useCallback(
    (next: string | null) => {
      const q = new URLSearchParams(params.toString())
      if (next === null) q.delete('kind')
      else q.set('kind', next)
      const qs = q.toString()
      router.push(qs ? `${pathname}?${qs}` : pathname, { scroll: false })
    },
    [params, pathname, router],
  )

  const setOpen = useCallback(
    (next: string | null) => {
      const q = new URLSearchParams(params.toString())
      if (next === null) q.delete('open')
      else q.set('open', next)
      const qs = q.toString()
      router.push(qs ? `${pathname}?${qs}` : pathname, { scroll: false })
    },
    [params, pathname, router],
  )

  const answer = useCallback(
    async (item: ResolveItem, choice: ResolveChoice, target?: number) => {
      setBusyId(item.id)
      setItemErrors((e) => {
        if (!(item.id in e)) return e
        const rest = { ...e }
        delete rest[item.id]
        return rest
      })
      try {
        const res = await resolveItem(item.id, {
          choice: choice.choice,
          ...(target !== undefined ? { target } : {}),
        })
        reportOutcome(res)
        // The answered row leaves in place. The whole queue does NOT
        // rebuild under the reader: a worklist that jumps after every
        // click is worse than a count that is briefly one out.
        list.update((prev) => prev.filter((i) => i.id !== item.id))
        // Answering from the drawer closes it through the same removal:
        // the drawer renders the open item only while the list holds it,
        // and the URL lets go so a reload does not chase a decided row.
        if (openId === item.id) setOpen(null)
        const expected = total === null ? null : Math.max(0, total - 1)
        setTotal(expected)
        onTotal(expected)

        // Some answers reach past their own row: rejecting a match hands
        // the message back as unmatched (total unchanged), assigning one
        // can OPEN an action item, and accepting a status can retire the
        // sibling proposals on the same application that nobody answered.
        // Rather than knowing which verbs those are - the whole point here
        // is that this page knows no verb names - the counts are re-read
        // and compared against "one fewer". A disagreement IS the signal
        // that the answer travelled, and it earns a notice instead of a
        // silent rebuild.
        listResolveQueue({ limit: 1, kinds: kind ? [kind] : undefined })
          .then((fresh) => {
            setTotal(fresh.total)
            onTotal(fresh.total)
            setByRank(fresh.by_rank)
            rememberKinds(fresh.by_kind, kind !== null)
            if (kind === null) setPopulationTotal(fresh.total)
            if (expected !== null && fresh.total !== expected) {
              setSpilled(true)
            }
          })
          .catch(() => {
            // The decision landed; only the counts are now uncertain, and
            // claiming a fresh count we do not have would be the lie.
            setSpilled(true)
          })
      } catch (e) {
        const code = e instanceof TrackerApiError ? e.code : null
        setItemErrors((prev) => ({
          ...prev,
          [item.id]:
            code === 'STALE'
              ? // Older than the data. Reloading is the fix; retrying the
                // same answer against a moved row is not.
                'This changed since the page loaded, so the answer was not recorded. Reload to see where it stands now.'
              : code === 'DISMISSED'
                ? // The queue never offers a dismissed application as a
                  // candidate, so reaching this means the page is stale.
                  'That application has been dismissed, so nothing was attached to it. Reload to see the current candidates.'
                : e instanceof Error
                  ? e.message
                  : 'could not record that decision',
        }))
      } finally {
        setBusyId(null)
      }
    },
    [onTotal, total, kind, rememberKinds, openId, setOpen, list],
  )

  const kinds = Object.entries(byKind).sort((a, b) => b[1] - a[1])
  // Nothing has loaded yet: the strips above the table hold their rows as
  // placeholders, so the table does not drop when they arrive.
  const firstLoad = list.status === 'loading' && total === null
  const openItem = items.find((i) => i.id === openId) ?? null

  return (
    <div className="mt-4">
      <Panel flush>
        {/* Chips filter by re-fetching, never by hiding loaded rows: the
              server ranks across the whole population before paging, so a
              client-side slice would misstate both order and counts. */}
        {firstLoad && kind === null && (
          <ToolbarRow className="px-4 py-3">
            <Skeleton className="h-[22px] w-24" />
            <Skeleton className="h-[22px] w-28" />
            <Skeleton className="h-[22px] w-20" />
          </ToolbarRow>
        )}
        {(kinds.length > 1 || kind !== null) && (
          <ToolbarRow className="px-4 py-3">
            <Tag
              tone={kind === null ? 'accent' : 'quiet'}
              onClick={() => setKind(null)}
            >
              Everything {populationTotal !== null && fmtInt(populationTotal)}
            </Tag>
            {kinds.map(([k, n]) => (
              <Tag
                key={k}
                tone={kind === k ? 'accent' : 'quiet'}
                onClick={() => setKind(k)}
              >
                {humanize(k)} {fmtInt(n)}
              </Tag>
            ))}
          </ToolbarRow>
        )}

        {/* Stated, not acted on: the reader decides when the list
              rebuilds, because it rebuilding by itself mid-decision is
              the behaviour this whole page is trying not to have. */}
        {spilled && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--x-hair)] bg-[var(--x-wash)] px-4 py-2">
            <span className="text-sm text-[var(--x-slate)]">
              That answer changed more than the row you answered. The list below
              is out of date.
            </span>
            <RefreshButton onClick={refresh} loading={list.refreshing} />
          </div>
        )}

        <ViewBar
          surface="decisions"
          store={trackerViewStore}
          pristine={!deepLinked}
          current={{ kind: kind ?? '' }}
          onApply={(p) => setKind(p.kind || null)}
        />

        {/* What is below the fold, so a first page of fifty does not
              read as the whole of it. */}
        {firstLoad && (
          <div className="border-b border-[var(--x-hair)] px-4 py-3 text-sm leading-relaxed">
            <Skeleton className="inline-block h-3 w-72 align-middle" />
          </div>
        )}
        {/* Kept through a load (the next page, a kind flip) rather than
              dropped and re-added, which moved the table each time. */}
        {Object.keys(byRank).length > 0 && (
          <div className="border-b border-[var(--x-hair)] px-4 py-3">
            <Signal>
              {Object.entries(byRank)
                .map(([label, n]) => `${fmtInt(n)} ${label}`)
                .join(' · ')}
              .
            </Signal>
          </div>
        )}

        {/* A ledger, not a stack of cards: one row per decision with
              the verbs on the row, and the evidence (message, thread,
              application record) behind the chevron. Fifty cards of six
              blocks each was the wall this replaces. */}
        <Ledger minW={960} stack busy={list.switching}>
          <LedgerHead>
            <Th>When</Th>
            <Th>Waiting on you</Th>
            <Th>Kind</Th>
            <Th className="w-72">Decide</Th>
            <td className="w-8" />
          </LedgerHead>
          <tbody>
            {items.map((item) => (
              <ResolveItemRow
                key={item.id}
                item={item}
                busy={busyId === item.id}
                error={itemErrors[item.id]}
                onChoose={(choice, target) => answer(item, choice, target)}
                onOpenContext={() => setOpen(item.id)}
              />
            ))}
            <ConnectionRows
              list={list}
              cells={['short', 'wide', 'tag', 'wide', 'chevron']}
            />
          </tbody>
        </Ledger>
        <ConnectionFooter
          list={{ ...list, total }}
          noun="decisions"
          empty={
            kind
              ? 'Nothing of this kind is waiting on you.'
              : 'Nothing is waiting on you. Every match, proposal and action has an answer.'
          }
        />
      </Panel>

      <ResolveContextDrawer
        item={openItem}
        busy={busyId === openItem?.id}
        error={openItem ? itemErrors[openItem.id] : undefined}
        onClose={() => setOpen(null)}
        onChoose={(choice, target) =>
          openItem && answer(openItem, choice, target)
        }
        // A correction made inside the drawer (detach, reassign, dismiss)
        // changed data this queue was ranked over, which is the same
        // situation as an answer that spilled: say the list is stale and
        // let the reader choose when it rebuilds.
        onChanged={() => setSpilled(true)}
      />
    </div>
  )
}

/** The log half: what has already been decided, overturned answers included. */
function DecidedTab({
  onTotal,
  onControls,
}: {
  onTotal: (n: number | null) => void
  onControls: (controls: ListControls) => void
}) {
  const list = useConnection<ResolveDecision>({
    query: 'history',
    nodeKey: (d) => d.id,
    fetchPage: (after, first) => {
      const offset = offsetFromCursor(after)
      return trackerRead(() =>
        listResolveHistory({ limit: first, offset }),
      ).then((d) =>
        offsetConnection(
          d.decisions,
          offset,
          d.decisions.length > 0 && offset + d.decisions.length < d.total,
          d.total,
        ),
      )
    },
  })
  const rows = list.nodes
  const total = list.total
  useEffect(() => {
    if (total !== null) onTotal(total)
  }, [total, onTotal])
  const { refresh, refreshing } = list
  useEffect(() => {
    onControls({ refresh, refreshing })
  }, [onControls, refresh, refreshing])

  return (
    <div className="mt-4">
      <Panel flush>
        <Ledger minW={800}>
          <LedgerHead>
            <Th>When</Th>
            <Th>Decision</Th>
            <Th>Kind</Th>
            <Th>Answer</Th>
            <Th>By</Th>
          </LedgerHead>
          <tbody>
            {rows.map((d) => (
              <tr
                key={d.id}
                className="border-b border-[var(--x-hair)] align-top last:border-0"
              >
                <Td nowrap className="py-2 text-[var(--x-slate)] tabular-nums">
                  {fmtDateTime(d.at)}
                </Td>
                <Td className="py-2 text-[var(--x-ink)]">{d.summary}</Td>
                <Td className="py-2">
                  <Tag tone="quiet">{humanize(d.kind)}</Tag>
                </Td>
                <Td className="py-2">
                  <span className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                    <span>{humanize(d.decision)}</span>
                    {/* An overturned answer stays visible and says so:
                          one that vanishes takes the evidence that the
                          rule was wrong with it. */}
                    {d.superseded_by && (
                      <Tag tone="quiet">later overturned</Tag>
                    )}
                    {d.supersedes && (
                      <SubLine className="inline">
                        replaced an earlier answer
                      </SubLine>
                    )}
                  </span>
                </Td>
                <Td nowrap className="py-2 text-[var(--x-slate)]">
                  {/* An administrator may correct another user's mailbox,
                        and that user is deliberately told when it happened.
                        The article follows the word: "by an owner" was the
                        template asserting grammar the value broke. */}
                  {d.by === 'you'
                    ? 'you'
                    : `${/^[aeiou]/i.test(d.by) ? 'an' : 'a'} ${humanize(d.by).toLowerCase()}`}
                </Td>
              </tr>
            ))}
            <ConnectionRows
              list={list}
              cells={['short', 'wide', 'tag', 'text', 'short']}
            />
          </tbody>
        </Ledger>
        <ConnectionFooter
          list={list}
          noun="decisions"
          empty="You have not decided anything yet. Answers you give in the inbox land here."
        />
      </Panel>
    </div>
  )
}

/**
 * One page answering "what is waiting on me", and one answering "what did
 * I decide".
 *
 * The four kinds arrive from a single ranked endpoint and render from the
 * verbs the server declares on each row, so this page knows no verb names
 * and computes no eligibility. The status-proposal feature had 1,159
 * offers and zero answers for months, not because the endpoints were
 * missing but because nothing here ever called them.
 */
export default function InboxPage() {
  const router = useRouter()
  const pathname = usePathname()
  const params = useSearchParams()
  const tab = params.get('tab') === 'decided' ? 'decided' : 'waiting'
  const [waitingTotal, setWaitingTotal] = useState<number | null>(null)
  const [decidedTotal, setDecidedTotal] = useState<number | null>(null)
  const [controls, setControls] = useState<ListControls | null>(null)

  const setTab = useCallback(
    (next: 'waiting' | 'decided') => {
      const q = new URLSearchParams(params.toString())
      if (next === 'waiting') q.delete('tab')
      else q.set('tab', next)
      // The kind filter belongs to the queue, not to the log.
      q.delete('kind')
      const qs = q.toString()
      router.push(qs ? `${pathname}?${qs}` : pathname, { scroll: false })
    },
    [params, pathname, router],
  )

  return (
    <div>
      {/* Titled "Decisions" rather than "Inbox": the rail already has "All
          mail" wearing an inbox, and two inboxes teach two products. The
          route stays /inbox, which is what the API contract calls it. */}
      <PageHeader
        title="Decisions"
        count={waitingTotal !== null ? fmtInt(waitingTotal) : undefined}
        description="Everything waiting on a decision from you, in one place, most consequential first."
        actions={
          controls && (
            <RefreshButton
              onClick={controls.refresh}
              loading={controls.refreshing}
            />
          )
        }
      />
      <TabRow
        tabs={[
          {
            label: 'Waiting',
            // Grouped, like every other count on the page: a bare 9609
            // beside a header reading 9,609 looks like a second number.
            count:
              waitingTotal !== null
                ? fmtInt(waitingTotal)
                : tab === 'waiting'
                  ? null
                  : undefined,
            active: tab === 'waiting',
            onClick: () => setTab('waiting'),
          },
          {
            // No count until the log has been asked for. Showing nothing is
            // the honest state; showing 0 would claim it is empty.
            label: 'Decided',
            count: decidedTotal !== null ? fmtInt(decidedTotal) : undefined,
            active: tab === 'decided',
            onClick: () => setTab('decided'),
          },
        ]}
      />
      {tab === 'waiting' ? (
        <WaitingTab onTotal={setWaitingTotal} onControls={setControls} />
      ) : (
        <DecidedTab onTotal={setDecidedTotal} onControls={setControls} />
      )}
    </div>
  )
}
