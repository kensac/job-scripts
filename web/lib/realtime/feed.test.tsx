// @vitest-environment jsdom
import { act } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { domTest } from '@/tests/dom'
import { useLiveFeed } from '@/hooks/useLiveFeed'
import { useBoardSync } from '@/lib/jobs/tracker/use-board-sync'
import { createWindowRequests } from '@/lib/jobs/tracker/window-requests'

/** EventSource as the feed uses it: messages, a named `ready`, errors. */
class FakeSource {
  static CONNECTING = 0
  static OPEN = 1
  static CLOSED = 2
  static made: FakeSource[] = []
  readyState = FakeSource.CONNECTING
  onmessage: ((e: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  private named = new Map<string, Array<(e: { data: string }) => void>>()
  constructor(readonly url: string) {
    FakeSource.made.push(this)
  }
  addEventListener(name: string, fn: (e: { data: string }) => void) {
    this.named.set(name, [...(this.named.get(name) ?? []), fn])
  }
  close = vi.fn(() => {
    this.readyState = FakeSource.CLOSED
  })
  ready(resumed: boolean) {
    this.readyState = FakeSource.OPEN
    for (const fn of this.named.get('ready') ?? [])
      fn({ data: JSON.stringify({ resumed }) })
  }
  send(data: unknown) {
    this.onmessage?.({ data: JSON.stringify(data) })
  }
  /** The stream dropped; `closed` when the connect was refused outright. */
  drop(closed = false) {
    this.readyState = closed ? FakeSource.CLOSED : FakeSource.CONNECTING
    this.onerror?.()
  }
}

function Consumer({
  name,
  receive,
}: {
  name: string
  receive?: (e: number) => void
}) {
  const result = useLiveFeed<number>('own', { onEvent: receive })
  return (
    <output data-testid={name}>
      {result.state}:{result.data}:{result.gaps}
    </output>
  )
}

const text = (name: string) =>
  document.querySelector(`[data-testid="${name}"]`)?.textContent

describe('shared live feeds', () => {
  const dom = domTest()
  let source: () => FakeSource
  beforeEach(() => {
    FakeSource.made = []
    vi.stubGlobal('EventSource', FakeSource)
    source = () => FakeSource.made[FakeSource.made.length - 1]
  })

  it('shares one stream, keeps it after the drawer leaves, closes it after the last', async () => {
    await dom.render(
      <>
        <Consumer key="board" name="board" />
        <Consumer key="drawer" name="drawer" />
      </>,
    )
    expect(FakeSource.made).toHaveLength(1)
    expect(source().url).toBe('/api/v1/events')
    await dom.render(
      <>
        <Consumer key="board" name="board" />
      </>,
    )
    expect(source().close).not.toHaveBeenCalled()
    await act(async () => {
      source().ready(false)
      source().send(42)
    })
    expect(text('board')).toBe('live:42:0')
    await dom.render(null)
    expect(source().close).toHaveBeenCalledTimes(1)
  })

  it('a second reader immediately reflects an already-live feed', async () => {
    await dom.render(<Consumer name="board" />)
    await act(async () => source().ready(false))
    await dom.render(
      <>
        <Consumer name="board" />
        <Consumer name="drawer" />
      </>,
    )
    expect(text('drawer')).toBe('live::0')
  })

  it('delivers every event even when React batches rendering', async () => {
    const receive = vi.fn()
    await dom.render(<Consumer name="board" receive={receive} />)
    await act(async () => {
      source().send(1)
      source().send(2)
      source().send(3)
    })
    expect(receive.mock.calls.map(([value]) => value)).toEqual([1, 2, 3])
  })

  it('counts a gap only when the feed returns without replaying it', async () => {
    await dom.render(<Consumer name="board" />)
    await act(async () => source().ready(false))
    expect(text('board')).toBe('live::0')
    await act(async () => source().drop())
    expect(text('board')).toBe('connecting::0')
    await act(async () => source().ready(true))
    expect(text('board')).toBe('live::0')
    await act(async () => {
      source().drop()
      source().ready(false)
    })
    expect(text('board')).toBe('live::1')
  })

  it('reopens a refused feed with a growing wait, and not after the last reader leaves', async () => {
    vi.useFakeTimers()
    try {
      await dom.render(<Consumer name="board" />)
      await act(async () => source().drop(true))
      await act(async () => {
        vi.advanceTimersByTime(999)
      })
      expect(FakeSource.made).toHaveLength(1)
      await act(async () => {
        vi.advanceTimersByTime(1)
      })
      expect(FakeSource.made).toHaveLength(2)
      await act(async () => source().drop(true))
      await act(async () => {
        vi.advanceTimersByTime(1999)
      })
      expect(FakeSource.made).toHaveLength(2)
      await dom.render(null)
      await act(async () => {
        vi.advanceTimersByTime(60_000)
      })
      expect(FakeSource.made).toHaveLength(2)
    } finally {
      vi.useRealTimers()
    }
  })

  it('holds no stream while the tab is hidden, and re-reads when it is shown', async () => {
    const visibility = vi.spyOn(document, 'visibilityState', 'get')
    try {
      visibility.mockReturnValue('visible')
      await dom.render(<Consumer name="board" />)
      await act(async () => source().ready(false))
      expect(text('board')).toBe('live::0')
      visibility.mockReturnValue('hidden')
      await act(async () => {
        document.dispatchEvent(new Event('visibilitychange'))
      })
      expect(source().close).toHaveBeenCalledTimes(1)
      expect(text('board')).toBe('connecting::0')
      visibility.mockReturnValue('visible')
      await act(async () => {
        document.dispatchEvent(new Event('visibilitychange'))
      })
      expect(FakeSource.made).toHaveLength(2)
      await act(async () => source().ready(false))
      expect(text('board')).toBe('live::1')
    } finally {
      visibility.mockRestore()
    }
  })

  it('does not open a feed for a tab that starts hidden until it is shown', async () => {
    const visibility = vi.spyOn(document, 'visibilityState', 'get')
    try {
      visibility.mockReturnValue('hidden')
      await dom.render(<Consumer name="board" />)
      expect(FakeSource.made).toHaveLength(0)
      visibility.mockReturnValue('visible')
      await act(async () => {
        document.dispatchEvent(new Event('visibilitychange'))
      })
      expect(FakeSource.made).toHaveLength(1)
    } finally {
      visibility.mockRestore()
    }
  })

  it('retires stale reads and applies every board change before one reconciled refresh', async () => {
    vi.useFakeTimers()
    try {
      const requests = createWindowRequests()
      const actions = {
        invalidate: () => requests.invalidate(),
        afterReads: (fn: () => void) => requests.afterReads(fn),
        patch: vi.fn(),
        refresh: vi.fn(),
      }
      function Board() {
        useBoardSync(1, actions)
        return null
      }
      await dom.render(<Board />)
      await act(async () => source().ready(false))
      await act(async () => {
        vi.advanceTimersByTime(300)
      })
      actions.refresh.mockClear()
      const staleRead = requests.begin('board', 0)
      await act(async () => {
        source().send({
          type: 'board_row',
          job_id: 1,
          status: 'Applied',
          date_applied: '2026-09-24',
          hidden: false,
        })
        source().send({
          type: 'board_row',
          job_id: 2,
          status: 'Applied',
          date_applied: '2026-09-24',
          hidden: false,
        })
        source().send({ type: 'task', task: { status: 'done' } })
      })
      expect(staleRead()).toBe(false)
      expect(actions.patch.mock.calls.map(([p]) => [...p.ids])).toEqual([
        ['1'],
        ['2'],
      ])
      expect(actions.refresh).not.toHaveBeenCalled()
      await act(async () => {
        vi.advanceTimersByTime(300)
      })
      expect(actions.refresh).toHaveBeenCalledTimes(1)
      await dom.render(null)
    } finally {
      vi.useRealTimers()
    }
  })

  it('lets the first read land when the subscription comes up, then reconciles', async () => {
    vi.useFakeTimers()
    try {
      const requests = createWindowRequests()
      const actions = {
        invalidate: () => requests.invalidate(),
        afterReads: (fn: () => void) => requests.afterReads(fn),
        patch: vi.fn(),
        refresh: vi.fn(),
      }
      function Board() {
        useBoardSync(1, actions)
        return null
      }
      const firstRead = requests.begin('board', 0)
      await dom.render(<Board />)
      await act(async () => source().ready(false))
      await act(async () => {
        vi.advanceTimersByTime(1000)
      })
      expect(firstRead()).toBe(true)
      expect(actions.refresh).not.toHaveBeenCalled()
      await act(async () => {
        requests.end()
        vi.advanceTimersByTime(300)
      })
      expect(actions.refresh).toHaveBeenCalledTimes(1)
      await dom.render(null)
    } finally {
      vi.useRealTimers()
    }
  })

  it('reconciles once on return, ignores hidden focus, and does not poll', async () => {
    vi.useFakeTimers()
    const visibility = vi.spyOn(document, 'visibilityState', 'get')
    try {
      const actions = {
        invalidate: vi.fn(),
        afterReads: (fn: () => void) => fn(),
        patch: vi.fn(),
        refresh: vi.fn(),
      }
      function Board() {
        useBoardSync(1, actions)
        return null
      }
      await dom.render(<Board />)
      await act(async () => source().ready(false))
      await act(async () => {
        vi.advanceTimersByTime(300)
      })
      actions.refresh.mockClear()
      visibility.mockReturnValue('hidden')
      await act(async () => {
        window.dispatchEvent(new Event('focus'))
        vi.advanceTimersByTime(10000)
      })
      expect(actions.refresh).not.toHaveBeenCalled()
      visibility.mockReturnValue('visible')
      await act(async () => {
        window.dispatchEvent(new Event('focus'))
        document.dispatchEvent(new Event('visibilitychange'))
        vi.advanceTimersByTime(300)
      })
      expect(actions.refresh).toHaveBeenCalledTimes(1)
      expect(actions.patch).not.toHaveBeenCalled()
      await dom.render(null)
      await act(async () => {
        window.dispatchEvent(new Event('focus'))
        vi.advanceTimersByTime(10000)
      })
      expect(actions.refresh).toHaveBeenCalledTimes(1)
    } finally {
      visibility.mockRestore()
      vi.useRealTimers()
    }
  })

  it('reconciles after reconnecting without recovered events', async () => {
    vi.useFakeTimers()
    try {
      const actions = {
        invalidate: vi.fn(),
        afterReads: (fn: () => void) => fn(),
        patch: vi.fn(),
        refresh: vi.fn(),
      }
      function Board() {
        useBoardSync(1, actions)
        return null
      }
      await dom.render(<Board />)
      await act(async () => source().ready(false))
      await act(async () => {
        vi.advanceTimersByTime(300)
      })
      actions.refresh.mockClear()
      await act(async () => {
        source().drop()
        source().ready(false)
      })
      await act(async () => {
        vi.advanceTimersByTime(300)
      })
      expect(actions.refresh).toHaveBeenCalledTimes(1)
      await dom.render(null)
    } finally {
      vi.useRealTimers()
    }
  })
})
