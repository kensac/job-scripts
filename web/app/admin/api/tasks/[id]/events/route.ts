import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, listTaskEvents } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { connectionRead } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(
  req: NextRequest,
  ctx: { params: Promise<{ id: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const taskId = Number((await ctx.params).id)
  if (!Number.isInteger(taskId) || taskId < 1) {
    return NextResponse.json({ error: 'invalid task id' }, { status: 400 })
  }
  try {
    return NextResponse.json(
      await listTaskEvents(taskId, connectionRead(req.nextUrl.searchParams)),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
