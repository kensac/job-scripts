import 'server-only'
import type { PublicJobList, PublicJobListIndex } from '@/lib/jobs/lists/types'
import { JobListApiError, PICK_PARAMS } from '@/lib/jobs/lists/types'

/**
 * Server-side reads of the managed boards' public endpoints.
 *
 * These pages are meant to be INDEXED, so the first screen is rendered on
 * the server and a crawler gets the jobs in the HTML rather than a shell
 * plus a fetch it will not run. Pagination past the first page is the
 * browser's job and goes through `${BASE_PATH}/api/v1/public/job-lists/*`, which exists only
 * because a cursor click should not re-render the whole route.
 *
 * No token, no session, no identity header: these answers are public by
 * construction, and sending a credential to a public endpoint is how one
 * later starts depending on it.
 */
function base(): string {
  // Per call, not a module-scope capture: see the note in public-proxy.ts.
  const API_URL = process.env.JOBTRACKER_API_URL
  if (!API_URL) {
    throw new JobListApiError(
      'API_UNCONFIGURED',
      'the job list API is not configured',
      503,
    )
  }
  return API_URL.replace(/\/$/, '')
}

async function readJson<T>(path: string): Promise<T> {
  let res: Response
  try {
    res = await fetch(`${base()}${path}`, {
      headers: { accept: 'application/json' },
      // No data cache. The previous five-minute window meant an
      // unpublished board could still be rendered from a cached response,
      // which is the one thing this surface must never do. The API's own
      // ETag still does the real work of not re-sending an unchanged
      // projection.
      cache: 'no-store',
    })
  } catch {
    throw new JobListApiError(
      'UPSTREAM_UNREACHABLE',
      'could not reach the job list API',
      503,
    )
  }
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as {
      detail?: { code?: string; message?: string }
    } | null
    throw new JobListApiError(
      body?.detail?.code ?? `HTTP_${res.status}`,
      body?.detail?.message ?? `the API answered ${res.status}`,
      res.status,
    )
  }
  return (await res.json()) as T
}

export function getPublicJobLists(): Promise<PublicJobListIndex> {
  return readJson<PublicJobListIndex>('/v1/public/job-lists')
}

export function getPublicJobList(
  slug: string,
  opts: {
    limit?: number
    sort?: string
    dir?: string
    q?: string
    terms?: string
    location?: string
    remote?: string
    min_comp?: string
    comp_currency?: string
    comp_period?: string
    hide_restricted?: string
    with_facets?: string
    picks?: Partial<Record<(typeof PICK_PARAMS)[number], string[]>>
  } = {},
): Promise<PublicJobList> {
  const params = new URLSearchParams({ limit: String(opts.limit ?? 50) })
  // Only what was actually asked for: sending the API's own defaults back
  // to it makes every view look like an explicit choice, and it changes
  // the ETag, which is keyed on the query.
  for (const k of [
    'sort',
    'dir',
    'q',
    'terms',
    'location',
    'remote',
    'min_comp',
    'comp_currency',
    'comp_period',
    'hide_restricted',
    'with_facets',
  ] as const) {
    const v = opts[k]
    if (v) params.set(k, v)
  }
  for (const k of PICK_PARAMS)
    for (const v of opts.picks?.[k] ?? []) params.append(k, v)
  return readJson<PublicJobList>(
    `/v1/public/job-lists/${encodeURIComponent(slug)}?${params}`,
  )
}
