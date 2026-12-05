import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, getGroupPhrasings } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import {
  firstParam,
  offsetConnection,
  offsetFromCursor,
} from '@/app/admin/lib/connection'

/** `/admin/filter-insights/phrasings` returns at most this many a page. */
const PHRASINGS_MAX_PAGE = 500

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied

  const p = req.nextUrl.searchParams
  const promptHash = p.get('prompt_hash')
  if (!promptHash) {
    return NextResponse.json(
      { error: { code: 'BAD_REQUEST', message: 'prompt_hash is required' } },
      { status: 400 },
    )
  }
  try {
    // The page reads a connection; the API still pages by offset, so the
    // cursor is the next offset until it converts.
    const offset = offsetFromCursor(p.get('after'))
    const { phrasings, has_more, total_phrasings, total_decisions } =
      await getGroupPhrasings({
        promptHash,
        group: p.get('group') ?? undefined,
        days: p.get('days') ? Number(p.get('days')) : undefined,
        limit: firstParam(p, PHRASINGS_MAX_PAGE),
        offset,
      })
    return NextResponse.json({
      total_decisions,
      ...offsetConnection(phrasings, offset, has_more, total_phrasings),
    })
  } catch (e) {
    return adminErrorResponse(e)
  }
}
