'use client'

import type { ReactNode } from 'react'
import { useState } from 'react'
import {
  parsePostingPath,
  type ConsumerPath,
  type PathOutcome,
  type PathStep,
  type PostingPath,
} from '../lib/decision-path'
import { fmtDateTime } from '../lib/format'
import { useJsonResource } from '../lib/use-json-resource'
import { Btn, EmptyText, Hint, Notice, Skeleton, Tag } from '../ui/kit'

const TONE: Record<PathOutcome, 'good' | 'danger' | 'quiet'> = {
  passed: 'good',
  failed: 'danger',
  skipped: 'danger',
  pending: 'quiet',
  info: 'quiet',
}

const OUTCOME_WORD: Record<PathOutcome, string> = {
  passed: 'passed',
  failed: 'stopped',
  skipped: 'skipped',
  pending: 'waiting',
  info: 'note',
}

const BASIS_HINT = {
  recorded: 'A stored record says this happened.',
  evaluated_now:
    'This rule leaves no record, so it was checked again for this posting just now.',
}

/** Where one posting stopped, or got through, on its way to each board and
 * filter. One place for every reason: verdicts, gates, skips and reuse. */
export function DecisionPath({
  endpoint,
  revision = 0,
  actions,
  override,
  open,
}: {
  endpoint: string | null
  revision?: number
  /** Buttons for a step (re-check, explain), given the board or filter it is in. */
  actions?: (
    step: PathStep,
    consumer: ConsumerPath | null,
    path: PostingPath,
  ) => ReactNode
  /** A fresher reason for a step, e.g. from an explain the person just ran. */
  override?: (
    step: PathStep,
    consumer: ConsumerPath | null,
  ) => string | undefined
  /** Whether each board or filter starts expanded. */
  open?: boolean
}) {
  const [retry, setRetry] = useState(0)
  const { data, loading, error } = useJsonResource(
    endpoint,
    parsePostingPath,
    revision + retry,
  )
  if (loading) return <Skeleton className="h-24 w-full" />
  if (error)
    return (
      <Notice tone="danger">
        Could not load how this posting got here.{' '}
        <Btn size="sm" onClick={() => setRetry((value) => value + 1)}>
          Retry
        </Btn>
      </Notice>
    )
  if (!data) return null
  const expanded = open ?? data.consumers.length <= 3
  return (
    <div className="min-w-0 space-y-3">
      <Steps
        path={data}
        steps={data.steps}
        consumer={null}
        actions={actions}
        override={override}
      />
      {data.consumers.length === 0 && (
        <EmptyText>No board or filter reads postings like this one.</EmptyText>
      )}
      {data.consumers.map((consumer) => (
        <details
          key={`${consumer.kind}:${consumer.id ?? consumer.name}:${consumer.owner ?? ''}`}
          open={expanded}
          className="rounded border border-[var(--x-hair)] px-2 py-1.5"
        >
          <summary className="flex cursor-pointer flex-wrap items-center gap-2 text-xs">
            <span className="text-[var(--x-ink)]">{consumer.name}</span>
            {consumer.owner && (
              <span className="text-[var(--x-ash)]">{consumer.owner}</span>
            )}
            <Tag
              tone={
                consumer.included
                  ? 'good'
                  : consumer.steps.some(
                        (s) =>
                          s.outcome === 'failed' || s.outcome === 'skipped',
                      )
                    ? 'danger'
                    : 'quiet'
              }
              wrap
            >
              {consumer.summary}
            </Tag>
          </summary>
          <div className="pt-2">
            <Steps
              path={data}
              steps={consumer.steps}
              consumer={consumer}
              actions={actions}
              override={override}
            />
          </div>
        </details>
      ))}
    </div>
  )
}

function Steps({
  path,
  steps,
  consumer,
  actions,
  override,
}: {
  path: PostingPath
  steps: PathStep[]
  consumer: ConsumerPath | null
  actions?: (
    step: PathStep,
    consumer: ConsumerPath | null,
    path: PostingPath,
  ) => ReactNode
  override?: (
    step: PathStep,
    consumer: ConsumerPath | null,
  ) => string | undefined
}) {
  return (
    <ol className="space-y-1.5">
      {steps.map((step, index) => {
        const detail = override?.(step, consumer) ?? step.detail
        return (
          <li
            key={`${step.stage}:${step.check ?? ''}:${index}`}
            className="flex flex-wrap items-start gap-2"
          >
            <Tag tone={TONE[step.outcome]}>{OUTCOME_WORD[step.outcome]}</Tag>
            {/* basis-48: on a narrow panel the actions wrap under the step
                rather than squeezing its text to one word per line. */}
            <span className="min-w-0 flex-1 basis-48 text-xs text-[var(--x-slate)]">
              <span className="text-[var(--x-ink)]">{step.label}</span>
              {detail && <span>: {detail}</span>}
              <span className="text-[var(--x-ash)]">
                {' · '}
                <Hint text={BASIS_HINT[step.basis]}>
                  <span>
                    {step.basis === 'recorded' ? 'recorded' : 'checked now'}
                  </span>
                </Hint>
                {step.at ? `, ${fmtDateTime(step.at)}` : ''}
              </span>
            </span>
            {actions?.(step, consumer, path)}
          </li>
        )
      })}
    </ol>
  )
}
