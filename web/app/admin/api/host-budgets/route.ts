import { NextResponse } from 'next/server'
import { listHostBudgets } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { adminErrorOrNotDeployed } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

// The pace the fleet has learned per board host and egress address
// (job-scripts #384). A deploy without the endpoint answers 404, which
// the Hosts tab reads as "not served" and hides itself.
export async function GET() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    return NextResponse.json(await listHostBudgets())
  } catch (e) {
    return adminErrorOrNotDeployed(e)
  }
}
