import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, listAdminCompanies } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { connectionRead } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied

  const sp = req.nextUrl.searchParams
  const dir = sp.get('dir') === 'asc' ? 'asc' : 'desc'
  try {
    return NextResponse.json(
      await listAdminCompanies({
        q: sp.get('q') ?? undefined,
        applied: sp.get('applied') === 'true',
        has_comp: sp.get('has_comp') === 'true',
        repost: sp.get('repost') === 'true',
        sort: sp.get('sort') ?? undefined,
        dir,
        ...connectionRead(sp),
      }),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
