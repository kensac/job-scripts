import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, getAdminCompany } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

/** One company name in full, for the Companies drawer. */
export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const key = req.nextUrl.searchParams.get('key')
  if (!key) {
    return NextResponse.json(
      { error: { code: 'INVALID_REQUEST', message: 'key is required' } },
      { status: 400 },
    )
  }
  try {
    return NextResponse.json(await getAdminCompany(key))
  } catch (e) {
    return adminErrorResponse(e)
  }
}
