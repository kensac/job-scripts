'use client'

import { useCallback, useEffect, useMemo, useState } from 'react'
import { Play } from 'lucide-react'
import { toast } from 'sonner'
import type {
  JobProfilePopulation,
  JobProfileReport,
} from '@/app/admin/lib/api'
import { fmtDateTime, fmtInt, humanize } from '@/app/admin/lib/format'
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
  Notice,
  RefreshButton,
  TableSkeleton,
  Tag,
  Td,
  Th,
  Tr,
  taskTone,
} from '@/app/admin/ui/kit'
import { BASE_PATH } from '@/lib/base-path'

type State = 'loading' | 'loaded' | 'empty' | 'error'

function Population({
  title,
  description,
  rows,
}: {
  title: string
  description: string
  rows: JobProfilePopulation[]
}) {
  const max = Math.max(1, ...rows.map((row) => row.count))
  return (
    <Panel flush className="min-w-0">
      <PanelHead flush title={title} description={description} />
      {rows.length === 0 ? (
        <EmptyText>No classifications in this distribution.</EmptyText>
      ) : (
        <Ledger minW={360}>
          <LedgerHead>
            <Th>Value</Th>
            <Th right>Count</Th>
          </LedgerHead>
          <tbody>
            {rows.map((row) => (
              <Tr key={row.value}>
                <Td>
                  <div className="min-w-0">
                    <div className="truncate text-sm">
                      {humanize(row.value)}
                    </div>
                    <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-[var(--x-wash)]">
                      <div
                        className="h-full rounded-full bg-[var(--x-accent)]"
                        style={{ width: `${(row.count / max) * 100}%` }}
                      />
                    </div>
                  </div>
                </Td>
                <Td num>{fmtInt(row.count)}</Td>
              </Tr>
            ))}
          </tbody>
        </Ledger>
      )}
    </Panel>
  )
}

export default function JobProfilesPage() {
  const [report, setReport] = useState<JobProfileReport | null>(null)
  const [state, setState] = useState<State>('loading')
  const [running, setRunning] = useState(false)

  const load = useCallback(async () => {
    setState('loading')
    try {
      const response = await fetch(`${BASE_PATH}/admin/api/job-profiles`, {
        cache: 'no-store',
      })
      if (!response.ok) throw new Error(String(response.status))
      const data = (await response.json()) as JobProfileReport
      setReport(data)
      setState(data.classifications === 0 ? 'empty' : 'loaded')
    } catch {
      setState('error')
    }
  }, [])

  useEffect(() => void load(), [load])

  const progress = report?.latest_task?.progress
  const remaining = Math.max(0, (progress?.total ?? 0) - (progress?.done ?? 0))
  const truncations = useMemo(
    () =>
      report?.finish_reasons.reduce(
        (sum, row) =>
          sum + (/length|token|max_output/i.test(row.value) ? row.count : 0),
        0,
      ) ?? 0,
    [report],
  )

  async function run() {
    setRunning(true)
    try {
      const response = await fetch(`${BASE_PATH}/admin/api/job-profiles`, {
        method: 'POST',
      })
      if (!response.ok) throw new Error(String(response.status))
      const data = (await response.json()) as { task_id: number }
      toast.success(`Job profile task #${data.task_id} queued`)
      await load()
    } catch {
      toast.error('Could not start job profiles')
    } finally {
      setRunning(false)
    }
  }

  return (
    <>
      <PageHeader
        title="Job profiles"
        count={report ? fmtInt(report.distinct_jobs) : null}
        description="Coverage, output shape, and classifier health for the versioned job-profile derivation."
        actions={
          <>
            <RefreshButton onClick={() => void load()} />
            <Btn disabled={running} onClick={() => void run()}>
              <Play className="h-3.5 w-3.5" />
              {running ? 'Starting…' : 'Run now'}
            </Btn>
          </>
        }
      />

      {state === 'error' && (
        <LoadState state="error" noun="job profile report" />
      )}
      {/* The loaded view opens with a six-metric band, then the panels. */}
      {state === 'loading' && (
        <div className="space-y-4">
          <BandSkeleton cols={6} caption />
          <TableSkeleton rows={6} cols={4} />
        </div>
      )}
      {(state === 'loaded' || state === 'empty') && report && (
        <div className="space-y-4">
          {state === 'empty' && (
            <Notice>
              No current job profiles yet. Run the classifier to build the first
              shadow population.
            </Notice>
          )}
          {report.latest_task?.error && (
            <Panel
              className="border-[var(--x-danger-line)] text-sm text-[var(--x-danger)]"
              role="alert"
            >
              {report.latest_task.error}
            </Panel>
          )}
          <Band cols={6}>
            <Metric
              label="Profiled jobs"
              value={fmtInt(report.distinct_jobs)}
              caption={`${fmtInt(report.classifications)} observations`}
            />
            <Metric
              label="Superseded"
              value={fmtInt(report.superseded_observations)}
              caption="stale observations"
              danger={report.superseded_observations > 0}
            />
            <Metric
              label="Run remaining"
              value={fmtInt(remaining)}
              caption={progress?.label ?? 'latest run'}
            />
            <Metric
              label="Output p95"
              value={
                report.output_tokens_p95 == null
                  ? 'not measured'
                  : fmtInt(Math.round(report.output_tokens_p95))
              }
              caption="tokens, every run"
            />
            <Metric
              label="Output p99"
              value={
                report.output_tokens_p99 == null
                  ? 'not measured'
                  : fmtInt(Math.round(report.output_tokens_p99))
              }
              caption="tokens, every run"
            />
            <Metric
              label="Output max"
              value={
                report.output_tokens_max == null
                  ? 'not measured'
                  : fmtInt(report.output_tokens_max)
              }
              caption={`${fmtInt(truncations)} truncated, every run`}
              danger={truncations > 0}
            />
          </Band>

          <Panel>
            <PanelHead
              title="Latest run"
              description={`${report.classifier_version} · ${report.model}`}
            />
            {report.latest_task ? (
              <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
                <Tag tone={taskTone(report.latest_task.status)}>
                  #{report.latest_task.id} {humanize(report.latest_task.status)}
                </Tag>
                <span className="text-[var(--x-slate)]">
                  {fmtInt(progress?.done ?? 0)} of{' '}
                  {fmtInt(progress?.total ?? 0)}
                </span>
                <span className="text-[var(--x-ash)]">
                  started {fmtDateTime(report.latest_task.created_at)}
                </span>
              </div>
            ) : (
              <p className="mt-3 text-sm text-[var(--x-ash)]">
                No run has been started.
              </p>
            )}
          </Panel>

          <div className="grid min-w-0 gap-4 lg:grid-cols-2">
            <Population
              title="Role families"
              description="Current classifier population."
              rows={report.role_families}
            />
            <Population
              title="Career stages"
              description="Current classifier population."
              rows={report.career_stages}
            />
          </div>
          {/* Read from batch receipts, not job_profiles, so this counts
              every run of every classifier version and model. */}
          <Population
            title="Finish reasons"
            description="Every job-profile run's batch results, any classifier version or model."
            rows={report.finish_reasons}
          />
        </div>
      )}
    </>
  )
}
