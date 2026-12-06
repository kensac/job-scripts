import { afterEach, expect, it, vi } from 'vitest'
import { listBackground, replaceBackground } from './client'
import { BASE_PATH } from '@/lib/base-path'

vi.mock('posthog-js', () => ({ default: { capture: vi.fn() } }))

afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

const entry = (id: number) => ({
  id,
  kind: 'project',
  title: `entry ${id}`,
  url: null,
  period: null,
  body: 'body',
  created_at: '2026-11-29T00:00:00Z',
  updated_at: '2026-11-29T00:00:00Z',
})

it('follows the connection to its end, asking for the step it was given', async () => {
  const asked: string[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      asked.push(url)
      const after = new URL(url, 'http://x').searchParams.get('after')
      return Response.json(
        after
          ? {
              nodes: [entry(3)],
              page_info: { end_cursor: 'c3', has_next_page: false },
              total_count: 3,
            }
          : {
              nodes: [entry(1), entry(2)],
              page_info: { end_cursor: 'c2', has_next_page: true },
              total_count: 3,
            },
      )
    }),
  )
  const rows = await listBackground(2)
  expect(rows.map((r) => r.id)).toEqual([1, 2, 3])
  expect(asked).toEqual([
    `${BASE_PATH}/api/v1/user/background?first=2`,
    `${BASE_PATH}/api/v1/user/background?first=2&after=c2`,
  ])
})

it('surfaces a refused rename as the API error, not a success', async () => {
  vi.stubGlobal(
    'fetch',
    vi.fn(async () =>
      Response.json(
        {
          detail: {
            code: 'TITLE_TAKEN',
            message: 'another write-up already has this title',
          },
        },
        { status: 409 },
      ),
    ),
  )
  await expect(
    replaceBackground(1, {
      kind: 'project',
      title: 'taken',
      url: null,
      period: null,
      body: 'b',
    }),
  ).rejects.toMatchObject({ code: 'TITLE_TAKEN', status: 409 })
})
