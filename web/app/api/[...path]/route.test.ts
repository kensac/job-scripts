// @vitest-environment node
import { afterEach, describe, expect, it, vi } from 'vitest'
import { NextRequest } from 'next/server'
import { UPSTREAM_TIMEOUT_MS } from '@/lib/server-telemetry'
import { GET } from './route'

afterEach(() => {
  vi.unstubAllEnvs()
  vi.unstubAllGlobals()
  vi.useRealTimers()
})

describe('the API proxy and a live feed', () => {
  it('streams each event through as written and outlives the request bound', async () => {
    vi.useFakeTimers()
    vi.stubEnv('JOBTRACKER_API_URL', 'http://api.test')
    let push: (text: string) => void = () => {}
    let sent: RequestInit | undefined
    vi.stubGlobal(
      'fetch',
      vi.fn(async (_url: string, init: RequestInit) => {
        sent = init
        const body = new ReadableStream<Uint8Array>({
          start(c) {
            push = (text) => c.enqueue(new TextEncoder().encode(text))
          },
        })
        return new Response(body, {
          headers: {
            'content-type': 'text/event-stream',
            'cache-control': 'no-cache, no-transform',
            'x-accel-buffering': 'no',
          },
        })
      }),
    )
    const req = new NextRequest('https://tracker.example/api/v1/events', {
      headers: { 'last-event-id': 'e.3', cookie: 'jt_session=s' },
    })
    const res = await GET(req, {
      params: Promise.resolve({ path: ['v1', 'events'] }),
    })
    expect(new Headers(sent?.headers).get('last-event-id')).toBe('e.3')
    expect(res.headers.get('x-accel-buffering')).toBe('no')
    const reader = res.body!.getReader()
    const decode = new TextDecoder()

    push('event: ready\ndata: {"resumed":true}\n\n')
    expect(decode.decode((await reader.read()).value)).toContain('ready')
    vi.advanceTimersByTime(UPSTREAM_TIMEOUT_MS * 2)
    expect(sent?.signal?.aborted).toBe(false)
    push('data: {"type":"task"}\n\n')
    expect(decode.decode((await reader.read()).value)).toContain('task')
    await reader.cancel()
  })
})
