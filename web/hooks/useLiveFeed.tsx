'use client'

import { useEffect, useLayoutEffect, useRef, useState } from 'react'

import { subscribe, type Feed } from '@/lib/realtime/feed'

type FeedState = 'connecting' | 'live' | 'idle'

interface LiveFeed<T> {
  /** The most recent event on the feed since mount. */
  data: T | null
  state: FeedState
  /**
   * How many times the feed has come BACK without the API replaying what
   * was sent meanwhile (an API restart, a laptop asleep past the replay
   * window). Those events are gone for good, so a consumer that keeps state
   * from events must re-read when this changes. Stays 0 for the first
   * connect and for replayed drops.
   */
  gaps: number
}

/**
 * Read one of the API's live feeds (lib/realtime/feed.ts) and track its
 * latest event. Every component on the page reading the same feed shares
 * one stream.
 *
 * Pass `feed = null` to stay idle (before the person is known, say),
 * mirroring the disabled-query pattern used elsewhere in the app.
 */
export function useLiveFeed<T = unknown>(
  feed: Feed | null,
  options?: {
    /** Every event, without React's latest-value batching. */
    onEvent?: (data: T) => void
  },
): LiveFeed<T> {
  const [data, setData] = useState<T | null>(null)
  const [state, setState] = useState<FeedState>('idle')
  const [gaps, setGaps] = useState(0)
  const receive = useRef(options?.onEvent)
  useLayoutEffect(() => {
    receive.current = options?.onEvent
  })

  useEffect(() => {
    setData(null)
    setGaps(0)
    if (!feed) {
      setState('idle')
      return
    }
    // Whether this reader has seen the feed live already: the next `ready`
    // is then a return, not a start.
    let seen = false
    const { live, leave } = subscribe(feed, (signal) => {
      if (signal.kind === 'event') {
        receive.current?.(signal.data as T)
        setData(signal.data as T)
      } else if (signal.kind === 'ready') {
        setState('live')
        if (seen && !signal.resumed) setGaps((g) => g + 1)
        seen = true
      } else {
        setState('connecting')
      }
    })
    seen = live
    setState(live ? 'live' : 'connecting')
    return leave
  }, [feed])

  return { data, state, gaps }
}
