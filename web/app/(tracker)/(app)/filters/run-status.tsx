import Link from 'next/link'
import { Play } from 'lucide-react'
import { Btn, Meter, Notice, Panel } from '@/app/admin/ui/kit'
import type { RunBlocked, TaskInfo } from '@/lib/jobs/tracker/types'

/**
 * What the last save did to the re-run, and the re-run in progress: the
 * banners above the page's two columns.
 */
export function RunStatus({
  blocked,
  blockedMessage,
  blockedFilterId,
  task,
  startRun,
}: {
  blocked: RunBlocked
  blockedMessage: string | null
  blockedFilterId: string | number | null
  task: TaskInfo | null
  startRun: (id: string | number) => void
}) {
  return (
    <>
      {/* DEFERRED is a schedule, not a fault: neutral, the server's
          sentence, and the way to run that filter now. */}
      {blocked === 'DEFERRED' && (
        <Notice
          tone="quiet"
          className="mb-4"
          actions={
            blockedFilterId !== null ? (
              <Btn
                variant="outline"
                disabled={task !== null}
                onClick={() => startRun(blockedFilterId)}
              >
                <Play className="h-3.5 w-3.5" strokeWidth={1.5} />
                Run it now
              </Btn>
            ) : undefined
          }
        >
          Saved.{' '}
          {blockedMessage ??
            'The re-run waits for the next scheduled pass over your board.'}
        </Notice>
      )}
      {/* Warn, not crimson: the message begins "Saved." and nothing
          failed; a re-run waiting on a key is a condition, not a wrong. */}
      {blocked && blocked !== 'DEFERRED' && (
        <Notice tone="warn" className="mb-4">
          Saved, but the re-run is waiting.{' '}
          {blockedMessage ??
            (blocked === 'NO_API_KEY'
              ? 'No AI key is active for your account.'
              : blocked === 'NO_MODEL'
                ? 'No model is available for your account.'
                : 'The shared AI budget for the past seven days is used up.')}{' '}
          {blocked === 'NO_MODEL' ? (
            <>
              <Link href="/settings" className="underline">
                Choose a model under AI &amp; keys
              </Link>{' '}
              to run.
            </>
          ) : (
            <>
              <Link href="/preferences" className="underline">
                Add your own OpenAI key
              </Link>{' '}
              to run without the cap; it is billed to you.
            </>
          )}
        </Notice>
      )}

      {/* A running task with no progress payload yet still explains the
          disabled button; without this the only reason lived in a hover
          title. */}
      {task && !task.progress && (
        <Panel className="mb-4">
          <span className="text-sm text-[var(--x-slate)]">
            Re-evaluating your board; progress appears as rows are checked.
          </span>
        </Panel>
      )}
      {task && task.progress && (
        <Panel className="mb-4">
          <Meter
            value={task.progress.done}
            max={Math.max(1, task.progress.total)}
            label={`Re-evaluating your board${task.progress.label ? ` (${task.progress.label})` : ''}`}
            right={`${task.progress.done}/${task.progress.total}`}
            tone="good"
          />
          <p className="mt-1 text-xs text-[var(--x-ash)]">
            Rows you have touched (status, dates, notes) always stay; only
            untouched rows are re-checked against the new filters.
          </p>
        </Panel>
      )}
    </>
  )
}
