import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, adminFetch } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import type { ConfigHistoryPage } from '@/app/admin/lib/config-observability'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const query = new URLSearchParams()
    for (const key of ['key', 'before_id', 'limit']) {
      const value = req.nextUrl.searchParams.get(key)
      if (value !== null) query.set(key, value)
    }
    return NextResponse.json(
      await adminFetch<ConfigHistoryPage>(
        'GET',
        `/admin/config/history?${query}`,
      ),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
