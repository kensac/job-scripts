'use client'

import { useCallback, useEffect, useLayoutEffect, useRef } from 'react'
import { useCentrifugoSubscription } from '@/hooks/useCentrifugo'
import {
  boardRowPatch,
  getUserChannelToken,
  isTerminal,
  type BoardRowPatch,
  type UserChannelEvent,
} from './realtime'

export function useBoardSync(
  userId: number | null,
  actions: {
    invalidate: () => void
    // Runs fn once the reads already on the wire have landed.
    afterReads: (fn: () => void) => void
    patch: (patch: BoardRowPatch) => void
    refresh: () => void
  },
) {
  const current = useRef(actions)
  useLayoutEffect(() => {
    current.current = actions
  })
  const pending = useRef<ReturnType<typeof setTimeout> | null>(null)
  const refresh = useCallback(() => {
    // Retire reads immediately, before their old values can undo a publication.
    current.current.invalidate()
    if (pending.current) clearTimeout(pending.current)
    // Preserve the board's existing row-update debounce to coalesce bursts.
    pending.current = setTimeout(() => {
      pending.current = null
      current.current.refresh()
    }, 300)
  }, [])
  const { state, gaps } = useCentrifugoSubscription<UserChannelEvent>(
    userId === null ? null : `jobtracker:user.${userId}`,
    {
      getToken: getUserChannelToken,
      onPublication: (event) => {
        const patch = boardRowPatch(event)
        if (patch) {
          refresh()
          current.current.patch(patch)
        } else if ('task' in event && isTerminal(event.task.status)) refresh()
      },
    },
  )
  useEffect(() => {
    // Also closes the gap between the first HTTP read and subscribing. No
    // publication has arrived, so nothing a read in flight returns can undo
    // one: let it land and reconcile after it. Retiring it here threw away
    // the board's first load and fetched it again, about a second.
    if (userId !== null && state === 'subscribed')
      current.current.afterReads(refresh)
  }, [state, gaps, refresh, userId])
  useEffect(() => {
    if (userId === null) return
    const returned = () => {
      if (document.visibilityState === 'visible') refresh()
    }
    window.addEventListener('focus', returned)
    document.addEventListener('visibilitychange', returned)
    return () => {
      window.removeEventListener('focus', returned)
      document.removeEventListener('visibilitychange', returned)
      if (pending.current) clearTimeout(pending.current)
      pending.current = null
    }
  }, [userId, refresh])
  return state
}
