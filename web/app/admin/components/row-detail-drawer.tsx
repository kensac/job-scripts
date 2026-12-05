'use client'

import { useState } from 'react'
import { Drawer, Notice, Skeleton, Tag, statusTone } from '@/app/admin/ui/kit'
import { ResponseDetail } from './response-detail'
import { useJsonResource } from '../lib/use-json-resource'
import type { QueryRow } from '@/app/admin/lib/types'
import { BASE_PATH } from '@/lib/base-path'

interface DetailResponse {
  query: QueryRow
  timeline: QueryRow[]
}

function parseDetail(payload: unknown): DetailResponse {
  const data = payload as DetailResponse | null
  if (!data?.query) throw new Error('bad shape')
  return {
    query: data.query,
    timeline: Array.isArray(data.timeline) ? data.timeline : [],
  }
}

export function RowDetailDrawer({
  id,
  onClose,
  onChanged,
}: {
  id: number | null
  onClose: () => void
  /** Called when a re-check inside the drawer records a new verdict, so
   *  the list behind it can drop the superseded row. */
  onChanged?: () => void
}) {
  const [reloadKey, setReloadKey] = useState(0)
  const { data, loading, error } = useJsonResource(
    id === null ? null : `${BASE_PATH}/admin/api/queries/${id}`,
    parseDetail,
    reloadKey,
  )

  const q = data?.query

  return (
    <Drawer
      open={id !== null}
      onClose={onClose}
      title={
        q ? (
          <div className="flex items-center gap-2">
            <Tag tone="quiet">{q.check_type}</Tag>
            <Tag tone={statusTone(q.status)}>{q.status}</Tag>
            <span className="text-sm text-[var(--x-ink)]">#{q.id}</span>
          </div>
        ) : (
          <span className="text-sm text-[var(--x-ink)]">Query detail</span>
        )
      }
    >
      {loading && <RowDetailSkeleton />}
      {error && (
        <Notice tone="danger">
          Could not load this query. Close the panel and try again; if it keeps
          happening, the tracker API may be down.
        </Notice>
      )}
      {q && (
        <ResponseDetail
          key={q.id}
          row={q}
          timeline={data?.timeline}
          onChanged={() => {
            setReloadKey((k) => k + 1)
            onChanged?.()
          }}
        />
      )}
    </Drawer>
  )
}

/** Matches ResponseDetail's resting shape: a tab row, then a two-column
 *  field grid, so the drawer does not shift once the query lands. */
function RowDetailSkeleton() {
  return (
    <div>
      <div className="mb-4 flex gap-6 border-b border-[var(--x-hair)] pb-2.5">
        {Array.from({ length: 4 }).map((_, i) => (
          <Skeleton key={i} className="h-4 w-16" />
        ))}
      </div>
      <div className="grid grid-cols-1 gap-x-4 gap-y-3 sm:grid-cols-2">
        {Array.from({ length: 6 }).map((_, i) => (
          <div key={i} className="space-y-1">
            <Skeleton className="h-2.5 w-20" />
            <Skeleton className="h-3.5 w-32" />
          </div>
        ))}
      </div>
    </div>
  )
}
