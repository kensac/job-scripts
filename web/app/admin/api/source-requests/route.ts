import { NextRequest, NextResponse } from 'next/server'
import {
  adminErrorResponse,
  listSourceRequestsAdmin,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { connectionRead } from '@/app/admin/api/route-helpers'

const STATUSES = ['open', 'added', 'dismissed', 'all'] as const
type Status = (typeof STATUSES)[number]

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

/** The requests inbox, as the API's connection. */
export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const params = req.nextUrl.searchParams
  const raw = params.get('status') ?? 'open'
  const status: Status = STATUSES.includes(raw as Status)
    ? (raw as Status)
    : 'open'
  try {
    const { first, after } = connectionRead(params)
    return NextResponse.json(
      await listSourceRequestsAdmin(status, first, after),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
