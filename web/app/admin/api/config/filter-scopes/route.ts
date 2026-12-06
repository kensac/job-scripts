import { NextResponse } from 'next/server'
import { adminErrorResponse, adminFetch } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import type { FilterScopeOptions } from '@/app/admin/lib/config-observability'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    return NextResponse.json(
      await adminFetch<FilterScopeOptions>(
        'GET',
        '/admin/config/filter-scopes',
      ),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
