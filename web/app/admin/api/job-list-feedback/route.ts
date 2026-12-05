import { NextRequest, NextResponse } from 'next/server'
import {
  adminErrorResponse,
  listJobListFeedback,
  resolveJobListFeedback,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { connectionRead } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'

const STATUSES = ['open', 'resolved', 'dismissed', 'all'] as const
type Status = (typeof STATUSES)[number]
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const raw = req.nextUrl.searchParams.get('status') ?? 'open'
    if (!STATUSES.includes(raw as Status)) {
      return NextResponse.json(
        {
          error: {
            code: 'INVALID_STATUS',
            message: `status must be one of ${STATUSES.join(', ')}`,
          },
        },
        { status: 400 },
      )
    }
    const sp = req.nextUrl.searchParams
    return NextResponse.json(
      await listJobListFeedback({
        status: raw as Status,
        lists: (sp.get('list') ?? '')
          .split(',')
          .map((slug) => slug.trim())
          .filter(Boolean),
        ...connectionRead(sp),
      }),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}

export async function POST(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const body = (await req.json().catch(() => null)) as {
      id?: unknown
      action?: unknown
      note?: unknown
    } | null
    // The id becomes a path segment upstream, so it must be exactly a
    // positive integer, never a string that could walk the path.
    if (
      !body ||
      !Number.isInteger(body.id) ||
      (body.id as number) <= 0 ||
      (body.action !== 'resolved' && body.action !== 'dismissed')
    ) {
      return NextResponse.json(
        {
          error: {
            code: 'INVALID_REQUEST',
            message:
              'a positive integer id and an action of resolved or dismissed are required',
          },
        },
        { status: 400 },
      )
    }
    await resolveJobListFeedback(
      body.id as number,
      body.action,
      typeof body.note === 'string' ? body.note : '',
    )
    return NextResponse.json({ ok: true })
  } catch (e) {
    return adminErrorResponse(e)
  }
}
