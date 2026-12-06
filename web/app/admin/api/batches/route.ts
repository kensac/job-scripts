import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, listBatches } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { numberParam } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const hours = numberParam(req.nextUrl.searchParams, 'hours', 72, 1, 720)
    return NextResponse.json(
      await listBatches(
        hours,
        req.nextUrl.searchParams.get('user') ?? undefined,
      ),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
