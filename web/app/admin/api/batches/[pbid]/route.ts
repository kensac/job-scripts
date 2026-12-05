import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, getBatchJobs } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { numberParam } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(
  req: NextRequest,
  ctx: { params: Promise<{ pbid: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const { pbid } = await ctx.params
  try {
    return NextResponse.json(
      await getBatchJobs(
        pbid,
        numberParam(req.nextUrl.searchParams, 'limit', 200, 1, 500),
        numberParam(req.nextUrl.searchParams, 'offset', 0, 0),
      ),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
