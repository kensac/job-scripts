import { NextResponse } from 'next/server'
import { adminErrorResponse, getTaskModelHistory } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(
  _req: Request,
  ctx: { params: Promise<{ purpose: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const { purpose } = await ctx.params
  try {
    return NextResponse.json({ rows: await getTaskModelHistory(purpose) })
  } catch (e) {
    return adminErrorResponse(e)
  }
}
