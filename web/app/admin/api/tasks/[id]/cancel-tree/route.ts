import { NextRequest } from 'next/server'
import { cancelAdminTaskTree } from '@/app/admin/lib/api'
import { taskRoute } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export function POST(
  _req: NextRequest,
  ctx: { params: Promise<{ id: string }> },
) {
  return taskRoute(ctx, cancelAdminTaskTree)
}
