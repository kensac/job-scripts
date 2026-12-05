import { NextResponse } from 'next/server'
import {
  AdminApiError,
  adminErrorResponse,
  getFilterOptions,
  getQueryOptions,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    try {
      return NextResponse.json(await getQueryOptions())
    } catch (e) {
      if (e instanceof AdminApiError && e.status === 404) {
        // Pre-options API: map the legacy vocabulary endpoint onto the new
        // shape so the pages render either way.
        const legacy = await getFilterOptions()
        return NextResponse.json({
          sources: [],
          check_types: legacy.check_types,
          statuses: legacy.statuses,
          contexts: legacy.configs,
          workers: [],
        })
      }
      throw e
    }
  } catch (e) {
    return adminErrorResponse(e)
  }
}
