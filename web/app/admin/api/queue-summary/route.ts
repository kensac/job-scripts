import { NextRequest, NextResponse } from 'next/server'
import { getQueueSummary } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import {
  adminErrorOrNotDeployed,
  numberParam,
} from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    return NextResponse.json(
      await getQueueSummary(
        numberParam(req.nextUrl.searchParams, 'hours', 6, 1, 168),
      ),
    )
  } catch (e) {
    return adminErrorOrNotDeployed(e)
  }
}
