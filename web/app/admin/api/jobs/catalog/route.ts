import { NextRequest, NextResponse } from 'next/server'
import { AdminApiError, listCatalogJobs } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { connectionRead } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

// The endpoint validates every value (a bad column filter is a 422); this
// only keeps the forwarded query to the keys it reads.
const FORWARDED = [
  'q',
  'sources',
  'column_filters',
  'board_user',
  'on_board',
  'sort',
  'dir',
  'with_total',
]

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const { first, after } = connectionRead(req.nextUrl.searchParams)
  const forwarded = new URLSearchParams({ first: String(first) })
  if (after) forwarded.set('after', after)
  for (const key of FORWARDED) {
    const value = req.nextUrl.searchParams.get(key)
    if (value) forwarded.set(key, value)
  }
  try {
    return NextResponse.json(await listCatalogJobs(forwarded))
  } catch (e) {
    // The page shows a refused filter's own sentence from detail.message.
    if (e instanceof AdminApiError) {
      return NextResponse.json(
        { detail: { code: e.code, message: e.message } },
        { status: e.status },
      )
    }
    throw e
  }
}
