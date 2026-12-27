// @vitest-environment jsdom
import { expect, it, vi } from 'vitest'
import { getPublicJobList, getPublicJobLists } from '@/lib/jobs/lists/server'
import { generateMetadata } from './page'

vi.mock('@/lib/jobs/lists/server', () => ({
  getPublicJobList: vi.fn(),
  getPublicJobLists: vi.fn(),
}))

const props = (slug: string) => ({
  params: Promise.resolve({ slug }),
  searchParams: Promise.resolve({}),
})

it("names a board from the index, without a board read of the metadata's own", async () => {
  vi.mocked(getPublicJobLists).mockResolvedValue({
    job_lists: [
      {
        slug: 'new-grad',
        name: 'New grad',
        description: 'Entry-level roles',
        job_count: 3,
        updated_at: null,
      },
    ],
  })
  expect(await generateMetadata(props('new-grad'))).toMatchObject({
    title: 'New grad',
    description: 'Entry-level roles',
    alternates: { canonical: '/lists/new-grad' },
  })
  expect(getPublicJobList).not.toHaveBeenCalled()

  // A slug the index does not hold is unknown or unpublished.
  expect(await generateMetadata(props('gone'))).toEqual({
    title: 'Job list',
    robots: { index: false, follow: false },
  })
})

it('serves an unreadable index as noindex rather than throwing', async () => {
  vi.mocked(getPublicJobLists).mockRejectedValue(new Error('down'))
  expect(await generateMetadata(props('new-grad'))).toEqual({
    title: 'Job list',
    robots: { index: false, follow: false },
  })
})
