import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, listQueries } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import {
  firstParam,
  pageFromCursor,
  pageNumberConnection,
} from '@/app/admin/lib/connection'

/** `/admin/queries` pages by number, up to this many rows a page. */
const QUERIES_MAX_PAGE = 500

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const sp = req.nextUrl.searchParams
    // The page reads a connection; the API still pages by number, so the
    // cursor is the next page's number until it converts.
    const page = pageFromCursor(sp.get('after'))
    const { rows, total, hasMore, filterable, sorts, sortable } =
      await listQueries({
        user: sp.get('user') ?? undefined,
        check_type: sp.get('check_type') ?? undefined,
        status: sp.get('status') ?? undefined,
        config: sp.get('config') ?? undefined,
        url: sp.get('url') ?? undefined,
        q: sp.get('q') ?? undefined,
        sources: (sp.get('sources') ?? '').split(',').filter(Boolean),
        deep: sp.get('deep') === 'true',
        prompt_hash: sp.get('prompt_hash') ?? undefined,
        reason_group: sp.get('reason_group') ?? undefined,
        evidence_missing: sp.get('evidence_missing') === 'true',
        sort: sp.get('sort') ?? undefined,
        dir: (sp.get('dir') as 'asc' | 'desc') ?? undefined,
        page,
        pageSize: firstParam(sp, QUERIES_MAX_PAGE),
      })
    return NextResponse.json({
      ...pageNumberConnection(rows, page, hasMore, total),
      ...(filterable ? { filterable } : {}),
      ...(sorts ? { sorts } : {}),
      ...(sortable ? { sortable } : {}),
    })
  } catch (e) {
    return adminErrorResponse(e)
  }
}
