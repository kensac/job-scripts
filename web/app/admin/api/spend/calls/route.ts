import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, listSpendCalls } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { booleanParam, numberParam } from '@/app/admin/api/route-helpers'

import {
  firstParam,
  offsetConnection,
  offsetFromCursor,
} from '@/app/admin/lib/connection'

/** `/admin/spend/calls` returns at most this many a page (`limit` le=500). */
const CALLS_MAX_PAGE = 500

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const p = req.nextUrl.searchParams
  try {
    // The drawer reads a connection; the API still pages by offset and
    // says how many there are rather than whether more follow, so the
    // cursor is the next offset until it converts.
    const offset = offsetFromCursor(p.get('after'))
    const { calls, ...envelope } = await listSpendCalls({
      purpose: p.get('purpose') ?? undefined,
      model: p.get('model') ?? undefined,
      batched: booleanParam(p, 'batched'),
      unpriced: booleanParam(p, 'unpriced'),
      user: p.get('user') ?? undefined,
      days: numberParam(p, 'days', 30, 1, 3650),
      limit: firstParam(p, CALLS_MAX_PAGE),
      offset,
    })
    return NextResponse.json({
      ...envelope,
      ...offsetConnection(
        calls,
        offset,
        calls.length > 0 && offset + calls.length < envelope.totals.calls,
        envelope.totals.calls,
      ),
    })
  } catch (e) {
    return adminErrorResponse(e)
  }
}
