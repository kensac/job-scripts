'use client'

import { useState } from 'react'
import { fmtDateTime, humanize } from '../lib/format'
import type { ConfigHistoryPage } from '../lib/config-observability'
import { useJsonResource } from '../lib/use-json-resource'
import {
  Btn,
  EmptyText,
  Notice,
  Panel,
  PanelHead,
  Skeleton,
  Timeline,
  TimelineEntry,
} from '../ui/kit'
import { BASE_PATH } from '@/lib/base-path'

function parseHistory(payload: unknown): ConfigHistoryPage {
  const data = payload as ConfigHistoryPage
  if (!Array.isArray(data?.items) || !('next_before_id' in data))
    throw new Error('Invalid config history response')
  return data
}

export function ConfigHistory({ revision }: { revision: number }) {
  const [cursor, setCursor] = useState<number | null>(null)
  const { data, loading, error } = useJsonResource(
    `${BASE_PATH}/admin/api/config/history?limit=25${cursor === null ? '' : `&before_id=${cursor}`}`,
    parseHistory,
    revision,
  )
  return (
    <Panel className="mt-4 min-w-0">
      <PanelHead title="Configuration history" />
      <p className="mb-3 text-xs text-[var(--x-slate)]">
        Recorded changes since history collection began. Earlier settings and
        changes made outside this writer are not reconstructed.
      </p>
      {loading && <Skeleton className="h-24 w-full" />}
      {error && (
        <Notice tone="danger">
          Could not load configuration history. This does not mean no changes
          were made.
        </Notice>
      )}
      {data?.items.length === 0 && (
        <EmptyText>No recorded changes on this page.</EmptyText>
      )}
      {data && (
        <>
          <Timeline>
            {data.items.map((item) => (
              <TimelineEntry key={item.id}>
                <div className="text-sm">{humanize(item.key)}</div>
                <div className="text-xs text-[var(--x-slate)]">
                  {fmtDateTime(item.created_at)} ·{' '}
                  {item.actor_user_id === null
                    ? 'Actor not recorded'
                    : `User ${item.actor_user_id}`}
                </div>
                <details className="mt-2 min-w-0 text-xs">
                  <summary className="cursor-pointer">Before and after</summary>
                  <div className="mt-2 grid min-w-0 gap-3 sm:grid-cols-2">
                    <div className="min-w-0">
                      <strong>Before</strong>
                      <pre
                        tabIndex={0}
                        className="mt-1 max-h-48 overflow-auto break-all whitespace-pre-wrap"
                      >
                        {item.old_value_present
                          ? JSON.stringify(item.old_value, null, 2)
                          : 'No stored value'}
                      </pre>
                    </div>
                    <div className="min-w-0">
                      <strong>After</strong>
                      <pre
                        tabIndex={0}
                        className="mt-1 max-h-48 overflow-auto break-all whitespace-pre-wrap"
                      >
                        {JSON.stringify(item.new_value, null, 2)}
                      </pre>
                    </div>
                  </div>
                </details>
              </TimelineEntry>
            ))}
          </Timeline>
          <div className="mt-3 flex flex-wrap gap-2">
            {cursor !== null && (
              <Btn onClick={() => setCursor(null)}>Newest changes</Btn>
            )}
            {data.next_before_id !== null && (
              <Btn onClick={() => setCursor(data.next_before_id)}>
                Older changes
              </Btn>
            )}
          </div>
        </>
      )}
    </Panel>
  )
}
