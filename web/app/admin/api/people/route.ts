import { NextRequest, NextResponse } from 'next/server'
import { listAdminUsers } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import {
  adminErrorOrNotDeployed,
  connectionRead,
} from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

/**
 * The Users page's people, most recently seen first, as the API's
 * connection. `/api/users` stays the lookup other pages resolve ids with.
 */
export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    return NextResponse.json(
      await listAdminUsers({
        ...connectionRead(req.nextUrl.searchParams),
        sort: 'last_seen_at',
        dir: 'desc',
      }),
    )
  } catch (e) {
    return adminErrorOrNotDeployed(e)
  }
}
