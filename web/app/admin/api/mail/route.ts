import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, listMail } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { booleanParam } from '@/app/admin/api/route-helpers'
import {
  firstParam,
  pageFromCursor,
  pageNumberConnection,
} from '@/app/admin/lib/connection'

/** `/admin/mail` pages by number, up to this many rows a page. */
const MAIL_MAX_PAGE = 200

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied

  const p = req.nextUrl.searchParams
  try {
    // The page reads a connection; the API still pages by number, so the
    // cursor is the next page's number until it converts.
    const page = pageFromCursor(p.get('after'))
    const pageSize = firstParam(p, MAIL_MAX_PAGE)
    const { rows, has_more, total, ...envelope } = await listMail({
      kind: p.get('kind') ?? undefined,
      user: p.get('user') ?? undefined,
      matched: booleanParam(p, 'matched'),
      source: p.get('source') ?? undefined,
      prefilter: booleanParam(p, 'prefilter'),
      method: p.get('method') ?? undefined,
      jobRelated: booleanParam(p, 'job_related'),
      q: p.get('q') ?? undefined,
      sort: p.get('sort') ?? undefined,
      dir: (p.get('dir') as 'asc' | 'desc') ?? undefined,
      page,
      pageSize,
    })
    return NextResponse.json({
      ...envelope,
      ...pageNumberConnection(
        rows,
        page,
        has_more ?? page * pageSize < total,
        total,
      ),
    })
  } catch (e) {
    return adminErrorResponse(e)
  }
}
