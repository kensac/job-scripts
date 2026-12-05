import { NextResponse } from 'next/server'
import { getCheckOptions } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { adminErrorOrNotDeployed } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    return NextResponse.json(await getCheckOptions())
  } catch (e) {
    // Not deployed yet: the drawer simply renders no model picker.
    return adminErrorOrNotDeployed(e)
  }
}
