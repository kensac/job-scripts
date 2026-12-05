import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, getAdminUserDetail } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(
  _req: NextRequest,
  ctx: { params: Promise<{ id: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied

  const { id } = await ctx.params
  if (!/^\d+$/.test(id)) {
    return NextResponse.json(
      { error: { code: 'BAD_ID', message: 'numeric id expected' } },
      { status: 400 },
    )
  }
  try {
    return NextResponse.json(await getAdminUserDetail(Number(id)))
  } catch (e) {
    return adminErrorResponse(e)
  }
}
