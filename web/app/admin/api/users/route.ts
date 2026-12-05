import { NextRequest, NextResponse } from 'next/server'
import { listAdminUsers } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import {
  adminErrorOrNotDeployed,
  connectionRead,
} from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

/** The most ids one lookup names: a page of queue rows names a handful. */
const IDS_LOOKUP = 200

/**
 * The people lookup other pages resolve user ids with, as the API's
 * connection: `ids=` names the people (job-scripts ids=), or the user
 * picker walks everyone by cursor.
 */
export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const sp = req.nextUrl.searchParams
  const ids = sp.get('ids') ?? undefined
  try {
    return NextResponse.json(
      await listAdminUsers({
        ...connectionRead(sp),
        ...(ids !== undefined ? { first: IDS_LOOKUP, ids } : {}),
        sort: sp.get('sort') ?? undefined,
        dir: sp.get('dir') ?? undefined,
      }),
    )
  } catch (e) {
    return adminErrorOrNotDeployed(e)
  }
}
