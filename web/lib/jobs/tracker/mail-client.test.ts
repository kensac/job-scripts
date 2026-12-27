import { afterEach, expect, it, vi } from 'vitest'
import { getMessageCandidates, readThread } from './client'
import { BASE_PATH } from '@/lib/base-path'

vi.mock('posthog-js', () => ({ default: { capture: vi.fn() } }))

afterEach(() => {
  vi.unstubAllGlobals()
})

it('leaves the thread and candidate limits to the API', async () => {
  const asked: string[] = []
  vi.stubGlobal(
    'fetch',
    vi.fn(async (url: string) => {
      asked.push(url)
      return Response.json({})
    }),
  )
  await readThread(7)
  await getMessageCandidates(7)
  await getMessageCandidates(7, 'acme co')
  const messages = `${BASE_PATH}/api/v1/user/messages`
  expect(asked).toEqual([
    `${messages}/7/thread`,
    `${messages}/7/candidates`,
    `${messages}/7/candidates?q=acme+co`,
  ])
})
