import { afterEach, describe, expect, it, vi } from 'vitest'
import { listJobsWindow } from './client'

const capture = vi.hoisted(() => vi.fn())
vi.mock('posthog-js', () => ({ default: { capture } }))
afterEach(() => {
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

const rules = [
  { field: 'notes', operator: 'contains', value: 'private, exact phrase' },
]
describe('board column filter contract', () => {
  it('sends the complete expression and preserves the server capabilities', async () => {
    const fields = [
      { key: 'notes', label: 'Notes', kind: 'text', operators: ['contains'] },
    ]
    const fetcher = vi.fn().mockResolvedValue(
      Response.json({
        rows: [],
        offset: 0,
        has_more: false,
        total: 0,
        column_filters: rules,
        filter_fields: fields,
      }),
    )
    vi.stubGlobal('fetch', fetcher)
    const result = await listJobsWindow({
      offset: 0,
      limit: 10,
      column_filters: rules,
    })
    const url = new URL(fetcher.mock.calls[0][0], 'http://localhost')
    expect(JSON.parse(url.searchParams.get('column_filters')!)).toEqual(rules)
    expect(result.filter_fields).toEqual(fields)
    expect(result.column_filters).toEqual(rules)
  })

  it('refuses to show an unfiltered result from a server without column support', async () => {
    vi.stubGlobal(
      'fetch',
      vi
        .fn()
        .mockResolvedValue(
          Response.json({ rows: [], offset: 0, has_more: false }),
        ),
    )
    await expect(
      listJobsWindow({ offset: 0, limit: 10, column_filters: rules }),
    ).rejects.toMatchObject({ code: 'API_TOO_OLD' })
  })

  it.each(['network', 'server'])(
    'keeps private query values out of %s failure telemetry',
    async (failure) => {
      const fetcher =
        failure === 'network'
          ? vi.fn().mockRejectedValue(new Error('offline'))
          : vi
              .fn()
              .mockResolvedValue(
                Response.json({ detail: 'Unavailable' }, { status: 503 }),
              )
      vi.stubGlobal('fetch', fetcher)
      await expect(
        listJobsWindow({
          offset: 0,
          limit: 10,
          search: 'private recruiter',
          column_filters: rules,
        }),
      ).rejects.toBeDefined()
      expect(capture).toHaveBeenCalledWith(
        'tracker_api_failure',
        expect.objectContaining({ path: '/user/jobs' }),
      )
      expect(JSON.stringify(capture.mock.calls)).not.toContain('private')
    },
  )
})
