import type { Metadata } from 'next'
import { cookies } from 'next/headers'
import { notFound } from 'next/navigation'
import { cache } from 'react'
import { getPublicJobList, getPublicJobLists } from '@/lib/jobs/lists/server'
import {
  JOB_LIST_PAGE_SIZE,
  JOB_LIST_SORTS,
  JobListApiError,
  PICK_PARAMS,
  type PublicJobList,
} from '@/lib/jobs/lists/types'
import { WEBSITE_URL } from '@/lib/constants'
import { BoardCard } from '../board-card'
import { Board } from './board'

/**
 * NOT CACHED, deliberately.
 *
 * `published` is a visibility boundary, and a cached page is a page that
 * keeps serving a board after it stops being public. Measured on
 * production: a board unpublished at the source answered 404 at the API
 * immediately, while this route still shipped its rendered rows, real
 * postings and all, inside a 200. Whatever the exact interaction of ISR,
 * stale-while-revalidate and streaming that produced it, the lesson is
 * the same: five minutes of "probably fine" is not a property you want on
 * a takedown.
 *
 * The cost is two upstream calls per render, the board and the index.
 */
export const dynamic = 'force-dynamic'

/** The index, read once per request: the metadata takes the board's name
 *  from it and the page its tabs. */
const publicLists = cache(getPublicJobLists)

type Props = {
  params: Promise<{ slug: string }>
  searchParams: Promise<Record<string, string | string[] | undefined>>
}

const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v)
const all = (v: string | string[] | undefined) =>
  v === undefined ? [] : Array.isArray(v) ? v : [v]

/**
 * A 404 (an unknown slug OR an unpublished board, deliberately
 * indistinguishable) calls `notFound()`; anything else rethrows so the
 * error boundary renders an honest failure rather than this page quietly
 * turning a 503 into an empty board.
 */
async function loadBoard(
  slug: string,
  opts: Parameters<typeof getPublicJobList>[1],
): Promise<PublicJobList> {
  try {
    return await getPublicJobList(slug, opts)
  } catch (err) {
    if (err instanceof JobListApiError && err.status === 404) notFound()
    throw err
  }
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { slug } = await params
  // Never notFound(). Calling it from generateMetadata resolves the
  // boundary OUTSIDE this segment, so an unknown slug rendered the root
  // not-found page instead of this route's own. The status is a separate,
  // measured problem: `app/(site)/loading.tsx` used to stream above this
  // route; it no longer does, but an unloadable board is served noindex
  // regardless, which a crawler takes over a status.
  //
  // The index holds the name and description of every published board,
  // and the page reads it anyway, so the metadata costs no call of its own.
  const board = await publicLists().then(
    (index) => index.job_lists.find((l) => l.slug === slug),
    () => undefined,
  )
  if (!board) {
    return { title: 'Job list', robots: { index: false, follow: false } }
  }
  const path = `/lists/${slug}`
  return {
    title: board.name,
    description: board.description,
    alternates: { canonical: path },
    openGraph: {
      title: board.name,
      description: board.description,
      url: `${WEBSITE_URL}${path}`,
      type: 'website',
    },
  }
}

export default async function JobListPage({ params, searchParams }: Props) {
  const { slug } = await params
  const sp = await searchParams
  // An order the list does not offer (a link saved when it offered more)
  // opens in the default order, which is also what the API falls back to.
  const asked = one(sp.sort)
  const sort = JOB_LIST_SORTS.find((s) => s === asked) ?? 'posted'
  const dir = one(sp.dir) ?? 'desc'
  const q = one(sp.q) ?? ''
  const terms = one(sp.terms) ?? ''

  // Server rendered in the order the URL asks for, so a shared link and a
  // crawler both get the view the address describes.
  const board = await loadBoard(slug, {
    limit: JOB_LIST_PAGE_SIZE,
    sort,
    dir,
    q,
    terms,
    location: one(sp.location),
    remote: one(sp.remote),
    min_comp: one(sp.min_comp),
    comp_currency: one(sp.comp_currency),
    comp_period: one(sp.comp_period),
    hide_restricted: one(sp.hide_restricted),
    with_facets: 'true',
    picks: Object.fromEntries(PICK_PARAMS.map((k) => [k, all(sp[k])])),
  })

  // The terms vocabulary is the API's count when it sends one; an older
  // API sends none, and then the page the server sent is the only
  // evidence of which values exist.
  const termOptions = board.facets
    ? board.facets.terms.map((t) => t.value)
    : [...new Set(board.jobs.flatMap((j) => j.terms ?? []))].sort()
  // Sorting and filtering belong to the expanded contract, and `job_id`
  // is the cheapest proof it is deployed. A page served by the older API
  // does not offer controls it cannot honour: FastAPI ignores unknown
  // query parameters, so a sort sent to it would silently do nothing,
  // which is worse than not being there.
  const expanded =
    board.matched_count !== undefined ||
    board.jobs.some((j) => j.job_id !== undefined)

  // The tabs need every list. A failure here must not take the board
  // down with it, so the board renders with just its own tab.
  let lists = [
    {
      slug,
      name: board.name,
      description: board.description,
      job_count: board.job_count,
      updated_at: board.updated_at,
    },
  ]
  try {
    const index = await publicLists()
    if (index.job_lists.length > 0) lists = index.job_lists
  } catch {
    // The board is the page; its own tab is enough to render it.
  }

  // The reader's column layout, so the server renders their columns
  // rather than the defaults reflowing after hydration. Untrusted; the
  // board parses it defensively. The name matches `columnsCookie` in
  // ../columns, which a server module cannot import.
  const savedColumns = (await cookies()).get(`job-lists-columns-${slug}`)?.value

  return (
    <BoardCard lists={lists} slug={slug}>
      <Board
        slug={slug}
        initial={board}
        initialSort={sort}
        initialDir={dir}
        initialQuery={q}
        savedColumns={savedColumns}
        termOptions={termOptions}
        expanded={expanded}
        publicUrl={`${WEBSITE_URL}/lists/${slug}`}
      />
    </BoardCard>
  )
}
