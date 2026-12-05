// @vitest-environment jsdom
import { act } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { EventEmitter } from 'node:events'
import { domTest } from '@/tests/dom'
import { useCentrifugoSubscription } from '@/hooks/useCentrifugo'
import { useBoardSync } from '@/lib/jobs/tracker/use-board-sync'
import { createWindowRequests } from '@/lib/jobs/tracker/window-requests'

const mock = vi.hoisted(() => ({
  client: {} as {
    getSubscription: () => Subscription | undefined
    newSubscription: () => Subscription
    removeSubscription: ReturnType<typeof vi.fn>
  },
}))
vi.mock('@/lib/centrifugo/client', () => ({ getCentrifuge: () => mock.client }))

class Subscription extends EventEmitter {
  state = 'unsubscribed'
  subscribe = vi.fn(() => {
    this.state = 'subscribed'
    this.emit('subscribed', { recovered: false })
  })
  unsubscribe = vi.fn(() => {
    this.state = 'unsubscribed'
    this.emit('unsubscribed')
  })
}

function Consumer({
  name,
  receive,
}: {
  name: string
  receive?: (e: number) => void
}) {
  const result = useCentrifugoSubscription<number>('user:one', {
    onPublication: receive,
  })
  return (
    <output data-testid={name}>
      {result.state}:{result.data}
    </output>
  )
}

describe('shared realtime subscriptions', () => {
  const dom = domTest()
  let sub: Subscription
  beforeEach(() => {
    sub = new Subscription()
    let existing: Subscription | undefined
    mock.client = {
      getSubscription: () => existing,
      newSubscription: () => {
        existing = sub
        return sub
      },
      removeSubscription: vi.fn(() => {
        existing = undefined
      }),
    }
  })

  it('keeps the board subscribed after its drawer unmounts', async () => {
    await dom.render(
      <>
        <Consumer key="board" name="board" />
        <Consumer key="drawer" name="drawer" />
      </>,
    )
    await dom.render(
      <>
        <Consumer key="board" name="board" />
      </>,
    )
    expect(sub.unsubscribe).not.toHaveBeenCalled()
    await act(async () => {
      if (sub.state === 'subscribed') sub.emit('publication', { data: 42 })
    })
    expect(dom.text()).toContain('subscribed:42')
    await dom.render(null)
    expect(sub.unsubscribe).toHaveBeenCalledTimes(1)
    expect(mock.client.removeSubscription).toHaveBeenCalledTimes(1)
  })

  it('a second consumer immediately reflects an already-live channel', async () => {
    await dom.render(
      <>
        <Consumer name="board" />
        <Consumer name="drawer" />
      </>,
    )
    expect(document.querySelector('[data-testid="drawer"]')?.textContent).toBe(
      'subscribed:',
    )
  })

  it('delivers every publication even when React batches rendering', async () => {
    const receive = vi.fn()
    await dom.render(<Consumer name="board" receive={receive} />)
    await act(async () => {
      sub.emit('publication', { data: 1 })
      sub.emit('publication', { data: 2 })
      sub.emit('publication', { data: 3 })
    })
    expect(receive.mock.calls.map(([value]) => value)).toEqual([1, 2, 3])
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
      await act(async () => {
        vi.advanceTimersByTime(300)
      })
      actions.refresh.mockClear()
      const staleRead = requests.begin('board', 0)
      await act(async () => {
        sub.emit('publication', {
          data: {
            type: 'board_row',
            job_id: 1,
            status: 'Applied',
            date_applied: '2026-09-24',
            hidden: false,
          },
        })
        sub.emit('publication', {
          data: {
            type: 'board_row',
            job_id: 2,
            status: 'Applied',
            date_applied: '2026-09-24',
            hidden: false,
          },
        })
        sub.emit('publication', {
          data: { type: 'task', task: { status: 'done' } },
        })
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
      await act(async () => {
        vi.advanceTimersByTime(300)
      })
      actions.refresh.mockClear()
      await act(async () => {
        sub.emit('subscribed', { recovered: false })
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
