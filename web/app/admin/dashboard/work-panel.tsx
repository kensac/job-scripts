'use client'

import Link from 'next/link'
import { useRouter } from 'next/navigation'
import {
  EmptyText,
  Ledger,
  LedgerHead,
  LoadState,
  Panel,
  PanelHead,
  quietLink,
  TableSkeleton,
  Td,
  Th,
  Tr,
} from '../ui/kit'
import { fmtAgo, fmtInt, humanize } from '../lib/format'
import type { AdminOverview } from '../lib/api'
import { cn } from '@/lib/utils'

/** Minutes as a person says them: "38m", "5h 12m", "2d 3h". */
function fmtWait(m: number): string {
  if (m < 60) return `${Math.round(m)}m`
  const h = Math.floor(m / 60)
  if (h < 24) return `${h}h ${Math.round(m % 60)}m`
  return `${Math.floor(h / 24)}d ${h % 24}h`
}

/**
 * Every task kind the fleet touched: what waits and for how long, what is
 * held right now, and how the last day went. This is where ingest, filter
 * runs, board runs, verification and mail all show whether they are
 * keeping up, in one table rather than one panel each. The server orders
 * it: failing kinds first, then the deepest backlog. A row opens the queue
 * filtered to that kind.
 */
export function WorkPanel({
  overview,
  failed,
}: {
  overview: AdminOverview | null
  failed: boolean
}) {
  const router = useRouter()
  const hours = overview?.recent_hours
  return (
    <Panel flush>
      <PanelHead
        flush
        title="Work by task kind"
        description={
          overview
            ? `Backlog now; done and failed over the last ${hours} hours, counted ${fmtAgo(overview.kinds_computed_at)}.`
            : 'Backlog now, and how the last day went.'
        }
      />
      {overview === null ? (
        failed ? (
          <div className="border-t border-[var(--x-hair)] px-4 py-3">
            <LoadState state="error" noun="task activity" />
          </div>
        ) : (
          <TableSkeleton rows={8} cols={5} />
        )
      ) : overview.kinds.length === 0 ? (
        <EmptyText>
          No task waited, ran or finished in the last {hours} hours.
        </EmptyText>
      ) : (
        <Ledger>
          <LedgerHead>
            <Th>Kind</Th>
            <Th right>Waiting</Th>
            <Th right className="max-sm:hidden">
              Running
            </Th>
            <Th right>Done</Th>
            <Th right>Failed</Th>
          </LedgerHead>
          <tbody>
            {overview.kinds.map((k) => {
              const href = `/admin/queue?kind=${encodeURIComponent(k.kind)}`
              return (
                <Tr
                  key={k.kind}
                  onOpen={() => router.push(href)}
                  label={`Open ${humanize(k.kind)} in the queue`}
                >
                  <Td>
                    <Link
                      href={href}
                      onClick={(e) => e.stopPropagation()}
                      className={quietLink}
                    >
                      {humanize(k.kind)}
                    </Link>
                  </Td>
                  <Td num>
                    {k.pending > 0 ? (
                      <>
                        {fmtInt(k.pending)}
                        {k.oldest_pending_minutes !== null && (
                          <span className="block text-xs text-[var(--x-ash)] sm:ml-1.5 sm:inline">
                            oldest {fmtWait(k.oldest_pending_minutes)}
                          </span>
                        )}
                      </>
                    ) : (
                      <span className="text-[var(--x-ash)]">0</span>
                    )}
                  </Td>
                  <Td
                    num
                    className={cn(
                      'max-sm:hidden',
                      !k.in_flight && 'text-[var(--x-ash)]',
                    )}
                  >
                    {fmtInt(k.in_flight)}
                  </Td>
                  <Td
                    num
                    className={k.done_recent ? '' : 'text-[var(--x-ash)]'}
                  >
                    {fmtInt(k.done_recent)}
                  </Td>
                  <Td num>
                    {k.failed_recent > 0 ? (
                      <span className="text-[var(--x-danger)]">
                        {fmtInt(k.failed_recent)}
                        {k.last_failed_at && (
                          <span className="block text-xs text-[var(--x-ash)] sm:ml-1.5 sm:inline">
                            last {fmtAgo(k.last_failed_at)}
                          </span>
                        )}
                      </span>
                    ) : (
                      <span className="text-[var(--x-ash)]">0</span>
                    )}
                  </Td>
                </Tr>
              )
            })}
          </tbody>
        </Ledger>
      )}
    </Panel>
  )
}
