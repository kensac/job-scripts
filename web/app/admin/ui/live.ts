'use client'

/**
 * Event-driven refresh for the admin: no polling anywhere. The Centrifugo
 * jobtracker:tasks channel fires on every task lifecycle change; consumers
 * pass a refetch callback and get it invoked (debounced) as work happens.
 * A manual RefreshButton covers the rest; when the socket is down, pages
 * simply show whatever was last loaded.
 */

import { useEffect, useRef } from 'react'
import { useCentrifugoSubscription } from '@/hooks/useCentrifugo'
import { getAdminTasksToken, type TaskEvent } from '@/lib/jobs/tracker/realtime'

export function useAdminLive(
  onActivity: () => void,
  { debounceMs = 2500 }: { debounceMs?: number } = {},
): { live: boolean; lastEvent: TaskEvent | null } {
  const { data, state, gaps } = useCentrifugoSubscription<TaskEvent>(
    'jobtracker:tasks',
    { getToken: getAdminTasksToken },
  )
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const cbRef = useRef(onActivity)
  cbRef.current = onActivity

  // A publication, or the channel coming back without the gap replayed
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

  return { live: state === 'subscribed', lastEvent: data }
}
