import { NextResponse } from 'next/server'
import { getHealth } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { adminErrorOrNotDeployed } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    return NextResponse.json(await getHealth())
  } catch (e) {
    return adminErrorOrNotDeployed(e)
  }
}
