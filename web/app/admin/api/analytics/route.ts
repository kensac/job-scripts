import { NextRequest, NextResponse } from 'next/server'
import {
  adminErrorResponse,
  getSourceAnalytics,
  type SourceAnalyticsSort,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { numberParam } from '@/app/admin/api/route-helpers'
import { LEDGER_STEP } from '@/app/admin/lib/ledger-step'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

const SORTS: SourceAnalyticsSort[] = [
  'source',
  'total',
  'still_open',
  'doa',
  'clearance',
  'cost',
  'apply',
]

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied

  const sp = req.nextUrl.searchParams
  const sort = sp.get('sort')
  try {
    return NextResponse.json(
      await getSourceAnalytics({
        first: numberParam(sp, 'first', LEDGER_STEP, 1, LEDGER_STEP),
        after: sp.get('after') || undefined,
        minSample: numberParam(sp, 'min_sample', 30, 1, 10_000),
        q: sp.get('q')?.slice(0, 200) || undefined,
        sort: SORTS.includes(sort as SourceAnalyticsSort)
          ? (sort as SourceAnalyticsSort)
          : 'total',
        dir: sp.get('dir') === 'asc' ? 'asc' : 'desc',
      }),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
