import { NextRequest } from 'next/server'
import { listTaskEvents } from '@/app/admin/lib/api'
import { connectionRead, taskRoute } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export function GET(
  req: NextRequest,
  ctx: { params: Promise<{ id: string }> },
) {
  return taskRoute(ctx, (taskId) =>
    listTaskEvents(taskId, connectionRead(req.nextUrl.searchParams)),
  )
}
