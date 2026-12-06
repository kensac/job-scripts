'use client'

/**
 * Event-driven refresh for the admin: no polling anywhere. The admin feed
 * fires on every task lifecycle change; consumers pass a refetch callback
 * and get it invoked (debounced) as work happens. A manual RefreshButton
 * covers the rest; when the feed is down, pages simply show whatever was
 * last loaded.
 */

import { useEffect, useRef } from 'react'
import { useLiveFeed } from '@/hooks/useLiveFeed'
import { type TaskEvent } from '@/lib/jobs/tracker/realtime'

export function useAdminLive(
  onActivity: () => void,
  { debounceMs = 2500 }: { debounceMs?: number } = {},
): { live: boolean; lastEvent: TaskEvent | null } {
  const { data, state, gaps } = useLiveFeed<TaskEvent>('admin')
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const cbRef = useRef(onActivity)
  cbRef.current = onActivity

  // An event, or the feed coming back without the gap replayed
  // (events lost for good): either way the page refetches, debounced.
  useEffect(() => {
    if (!data && gaps === 0) return
    if (timerRef.current) return // already scheduled; coalesce the burst
    timerRef.current = setTimeout(() => {
      timerRef.current = null
      cbRef.current()
    }, debounceMs)
  }, [data, gaps, debounceMs])

  useEffect(() => {
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current)
    }
  }, [])

  return { live: state === 'live', lastEvent: data }
}
