import { NextRequest, NextResponse } from 'next/server'
import {
  adminErrorResponse,
  listReports,
  resolveReport,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import {
  firstParam,
  pageFromCursor,
  pageNumberConnection,
} from '@/app/admin/lib/connection'

/** `/admin/reports` pages by number, up to this many rows a page. */
const REPORTS_MAX_PAGE = 200

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const status = (req.nextUrl.searchParams.get('status') ?? 'open') as
      'open' | 'resolved' | 'dismissed' | 'all'
    // The page reads a connection; the API still pages by number, so the
    // cursor is the next page's number until it converts.
    const params = req.nextUrl.searchParams
    const page = pageFromCursor(params.get('after'))
    const { rows, has_more, ...envelope } = await listReports(
      status,
      page,
      firstParam(params, REPORTS_MAX_PAGE),
      params.get('user') ?? undefined,
    )
    return NextResponse.json({
      ...envelope,
      ...pageNumberConnection(rows, page, has_more),
    })
  } catch (e) {
    return adminErrorResponse(e)
  }
}

export async function POST(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const body = (await req.json().catch(() => null)) as {
      id?: number
      action?: 'resolved' | 'dismissed'
      note?: string
    } | null
    if (!body?.id || !body.action) {
      return NextResponse.json(
        { error: 'id and action required' },
        { status: 400 },
      )
    }
    await resolveReport(body.id, body.action, body.note ?? '')
    return NextResponse.json({ ok: true })
  } catch (e) {
    return adminErrorResponse(e)
  }
}
