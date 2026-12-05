import { Meter, Panel } from '@/app/admin/ui/kit'
import { fmtInt } from '@/app/admin/lib/format'
import type { IngestProgress } from './source-ops'

/** Up to this many boards a pull shows a bar each; past it, one aggregate. */
const BARS_SHOWN_MAX = 12

/** Progress for a manual pull. */
export function PullProgress({
  ingestTasks,
  feedLive,
}: {
  ingestTasks: IngestProgress[] | null
  feedLive: boolean
}) {
  if (!ingestTasks || ingestTasks.length === 0) return null
  if (ingestTasks.length <= BARS_SHOWN_MAX) {
    return (
      <Panel className="mb-4">
        {/* The bars are fed by the live task stream; when it is down
                they cannot move, and bars sitting at "running" forever
                are the lie the big-pull branch already refuses. */}
        {!feedLive && (
          <p className="mb-2 text-xs text-[var(--x-ash)]">
            Live progress unavailable; the Queue page has the tasks.
          </p>
        )}
        <ul className="space-y-2">
          {ingestTasks.map((t) => (
            <li key={t.task_id} className="flex items-center gap-3 text-sm">
              <span className="w-48 shrink-0 truncate font-mono text-xs text-[var(--x-ink)]">
                {t.source}
              </span>
              <div className="h-1 flex-1 overflow-hidden rounded-full bg-[var(--x-wash)]">
                <div
                  className={`h-full rounded-full transition-[width] duration-500 ${t.status === 'failed' ? 'bg-[var(--x-danger)]' : 'bg-[var(--x-good)]'}`}
                  style={{
                    width:
                      t.status === 'done'
                        ? '100%'
                        : // Zero width until something is measured: a
                          // 5% sliver was a progress claim nothing
                          // supported.
                          `${t.total > 0 ? Math.round((t.done / t.total) * 100) : 0}%`,
                  }}
                />
              </div>
              <span className="w-16 shrink-0 text-right text-xs text-[var(--x-slate)] tabular-nums">
                {t.status === 'done'
                  ? 'done'
                  : t.status === 'failed'
                    ? 'failed'
                    : t.total > 0
                      ? `${t.done}/${t.total}`
                      : 'running'}
              </span>
            </li>
          ))}
        </ul>
      </Panel>
    )
  }
  const failed = ingestTasks.filter((t) => t.status === 'failed')
  const finished = ingestTasks.filter(
    (t) => t.status === 'done' || t.status === 'failed',
  ).length
  return (
    <Panel className="mb-4">
      {/* A whole-catalog pull is one story, not 389 bars: the count,
              an aggregate bar, and the failures by name. Live-fed; when
              the feed is down that is said rather than bars sitting at
              'running' forever. */}
      <Meter
        value={finished}
        max={ingestTasks.length}
        tone="good"
        aria-label={`Sources finished pulling, of ${fmtInt(ingestTasks.length)} total`}
        label={
          <>
            <span className="text-[var(--x-ink)]">
              Pulling {fmtInt(ingestTasks.length)} sources
            </span>{' '}
            <span className="text-xs text-[var(--x-slate)] tabular-nums">
              {fmtInt(finished)} finished
            </span>{' '}
            {failed.length > 0 && (
              <span className="text-xs text-[var(--x-danger)] tabular-nums">
                {fmtInt(failed.length)} failed
              </span>
            )}{' '}
            {!feedLive && (
              <span className="text-xs text-[var(--x-ash)]">
                live progress unavailable; the Queue page has the tasks
              </span>
            )}
          </>
        }
      />
      {failed.length > 0 && (
        <ul className="mt-2 space-y-1">
          {failed.map((t) => (
            <li key={t.task_id} className="flex items-baseline gap-2 text-xs">
              <span className="max-w-[12rem] min-w-0 truncate font-mono text-[var(--x-ink)]">
                {t.source}
              </span>
              <span className="min-w-0 truncate text-[var(--x-danger)]">
                {t.error || 'failed'}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  )
}
