'use client'
import { BASE_PATH } from '@/lib/base-path'

/**
 * The API's live feeds, read as server-sent events through this app's own
 * API proxy, which authenticates them like any other request. The API
 * decides who may read which feed (api.live_events in job-scripts holds the
 * contract):
 *
 * - `own`: the caller's own tasks and board rows (/v1/events);
 * - `admin`: every task, administrators only (/v1/admin/events).
 *
 * One EventSource per feed per tab, shared by every component reading it,
 * and closed when the last one leaves. A browser holds few connections per
 * origin over HTTP/1.1, so a stream per component would starve the page's
 * own requests.
 *
 * A hidden tab holds no stream: the feed closes when the tab is hidden and
 * opens again when it is shown. The reopened stream is a fresh connect, so
 * its `ready` says `resumed: false` and readers re-read what they keep from
 * events. Every open stream costs the server a socket and a queue, and a
 * person may hold only so many; tabs left in the background should not
 * spend them.
 */
export type Feed = 'own' | 'admin'

const URLS: Record<Feed, string> = {
  own: `${BASE_PATH}/api/v1/events`,
  admin: `${BASE_PATH}/api/v1/admin/events`,
}

/** What a feed tells the components reading it. */
export type FeedSignal =
  | { kind: 'event'; data: unknown }
  /** The stream is (again) up. `resumed: false` means events may have been
   *  missed since the last `ready`; a reader that keeps state from events
   *  re-reads it. */
  | { kind: 'ready'; resumed: boolean }
  /** The stream is down: reconnecting, or closed while the tab is hidden. */
  | { kind: 'down' }

type Listener = (signal: FeedSignal) => void

// EventSource reconnects on its own after a dropped stream (with
// Last-Event-ID, so the API can replay the gap). A refused connect (a 401,
// a 403 for a non-admin, a 429, the API down behind the proxy) closes it
// for good instead; this reopens it, waiting from a second, doubling, to a
// minute, so a feed the caller may not read costs one request a minute.
const RETRY_FIRST_MS = 1000
const RETRY_MAX_MS = 60_000

const hidden = () =>
  typeof document !== 'undefined' && document.visibilityState === 'hidden'

class Connection {
  private source: EventSource | null = null
  private timer: ReturnType<typeof setTimeout> | null = null
  private wait = RETRY_FIRST_MS
  readonly listeners = new Set<Listener>()
  /** Whether a `ready` has come and the stream has not dropped since. */
  live = false

  constructor(private readonly url: string) {}

  /** Open the stream unless it is open, a retry is waiting, or the tab is
   *  hidden (the visibility handler opens it when the tab is shown). */
  open() {
    if (this.source || this.timer || hidden()) return
    const source = new EventSource(this.url)
    this.source = source
    source.onmessage = (e: MessageEvent<string>) => {
      let data: unknown
      try {
        data = JSON.parse(e.data)
      } catch {
        return
      }
      this.emit({ kind: 'event', data })
    }
    source.addEventListener('ready', (e) => {
      let resumed = false
      try {
        resumed =
          (
            JSON.parse((e as MessageEvent<string>).data) as {
              resumed?: unknown
            }
          ).resumed === true
      } catch {}
      this.wait = RETRY_FIRST_MS
      this.live = true
      this.emit({ kind: 'ready', resumed })
    })
    source.onerror = () => {
      this.drop()
      if (source.readyState !== EventSource.CLOSED) return
      this.source = null
      this.timer = setTimeout(() => {
        this.timer = null
        if (this.listeners.size) this.open()
      }, this.wait)
      this.wait = Math.min(this.wait * 2, RETRY_MAX_MS)
    }
  }

  close() {
    this.source?.close()
    this.source = null
    if (this.timer) clearTimeout(this.timer)
    this.timer = null
    this.wait = RETRY_FIRST_MS
    this.drop()
  }

  private drop() {
    if (!this.live) return
    this.live = false
    this.emit({ kind: 'down' })
  }

  private emit(signal: FeedSignal) {
    for (const listener of [...this.listeners]) listener(signal)
  }
}

const connections = new Map<Feed, Connection>()

let watching = false
function watchVisibility() {
  if (watching || typeof document === 'undefined') return
  watching = true
  document.addEventListener('visibilitychange', () => {
    for (const connection of connections.values()) {
      if (hidden()) connection.close()
      else connection.open()
    }
  })
}

/**
 * Read a feed until the returned function is called. Returns whether the
 * shared stream was already live, so a late reader can show it at once
 * rather than wait for a `ready` that was sent before it came.
 */
export function subscribe(
  feed: Feed,
  listener: Listener,
): { live: boolean; leave: () => void } {
  watchVisibility()
  let connection = connections.get(feed)
  if (!connection) {
    connection = new Connection(URLS[feed])
    connections.set(feed, connection)
  }
  const c = connection
  c.listeners.add(listener)
  c.open()
  return {
    live: c.live,
    leave: () => {
      c.listeners.delete(listener)
      if (c.listeners.size) return
      c.close()
      connections.delete(feed)
    },
  }
}
