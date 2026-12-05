'use client'

import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import type { SubscribedContext, Subscription } from 'centrifuge'

import { getCentrifuge } from '@/lib/centrifugo/client'

type SubscriptionState = 'subscribing' | 'subscribed' | 'unsubscribed'

// A drawer and its board share a channel. Only its last consumer owns teardown.
const consumers = new WeakMap<Subscription, number>()

interface UseCentrifugoSubscription<T> {
  /** The most recent message published to the channel since mount. */
  data: T | null
  state: SubscriptionState
  error: string | null
  /**
   * How many times the subscription has come BACK without the server
   * recovering what was published meanwhile (a Centrifugo restart, a laptop
   * asleep past the history window). Every publication in that gap is gone
   * for good, so a consumer that keeps state from events must refetch when
   * this changes. Stays 0 for the first subscribe and for recovered drops.
   */
  gaps: number
}

/**
 * Subscribe to a Centrifugo channel and track the latest publication. Reuses
 * the shared connection, so multiple components subscribing to different
 * channels share one WebSocket.
 *
 * Pass `channel = null` to stay idle (e.g. before an id is known), mirroring
 * the disabled-query pattern used elsewhere in the app.
 */
export function useCentrifugoSubscription<T = unknown>(
  channel: string | null,
  options?: {
    /**
     * Per-channel subscription token fetcher, for namespaces that require
     * subscription JWTs (e.g. jobtracker:*). Called on subscribe and refresh.
     */
    getToken?: () => Promise<string>
    /** Every publication, without React's latest-value batching. */
    onPublication?: (data: T) => void
  },
): UseCentrifugoSubscription<T> {
  const [data, setData] = useState<T | null>(null)
  const [state, setState] = useState<SubscriptionState>('unsubscribed')
  const [error, setError] = useState<string | null>(null)
  const [gaps, setGaps] = useState(0)
  const getToken = options?.getToken
  const receive = useRef(options?.onPublication)
  useLayoutEffect(() => {
    receive.current = options?.onPublication
  })

  useEffect(() => {
    setData(null)
    setState('unsubscribed')
    setError(null)
    setGaps(0)
    if (!channel) return
    // Whether this channel has been subscribed once already in this
    // effect's lifetime: the next 'subscribed' is then a return, not a
    // start.
    let seen = false

    let centrifuge: ReturnType<typeof getCentrifuge>
    try {
      centrifuge = getCentrifuge()
    } catch (e) {
      // Realtime not configured in this environment; stay in fallback mode.
      setError(e instanceof Error ? e.message : 'realtime unavailable')
      return
    }
    // newSubscription throws if one already exists for the channel; reuse it.
    const sub: Subscription =
      centrifuge.getSubscription(channel) ??
      centrifuge.newSubscription(channel, getToken ? { getToken } : undefined)
    consumers.set(sub, (consumers.get(sub) ?? 0) + 1)

    const onPublication = (ctx: { data: T }) => {
      receive.current?.(ctx.data)
      setData(ctx.data)
    }
    const onSubscribing = () => setState('subscribing')
    const onSubscribed = (ctx: SubscribedContext) => {
      setState('subscribed')
      setError(null)
      // centrifuge-js resubscribes on its own after a drop; `recovered`
      // says whether the server replayed the gap (history on and short
      // enough) or the publications in between are lost.
      if (seen && !ctx.recovered) setGaps((g) => g + 1)
      seen = true
    }
    const onUnsubscribed = () => setState('unsubscribed')
    const onError = (ctx: { error: { message: string } }) =>
      setError(ctx.error.message)

    sub.on('publication', onPublication)
    sub.on('subscribing', onSubscribing)
    sub.on('subscribed', onSubscribed)
    sub.on('unsubscribed', onUnsubscribed)
    sub.on('error', onError)

    if (sub.state === 'unsubscribed') {
      sub.subscribe()
    } else if (sub.state === 'subscribed') {
      // Reusing a live subscription: its next 'subscribed' is a return.
      seen = true
      setState('subscribed')
      setError(null)
    } else {
      setState('subscribing')
    }

    return () => {
      sub.off('publication', onPublication)
      sub.off('subscribing', onSubscribing)
      sub.off('subscribed', onSubscribed)
      sub.off('unsubscribed', onUnsubscribed)
      sub.off('error', onError)
      const remaining = (consumers.get(sub) ?? 1) - 1
      if (remaining > 0) consumers.set(sub, remaining)
      else {
        consumers.delete(sub)
        sub.unsubscribe()
        centrifuge.removeSubscription(sub)
      }
    }
  }, [channel, getToken])

  return { data, state, error, gaps }
}
