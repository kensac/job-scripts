import { NextRequest, NextResponse } from 'next/server'
import { adminFetch, AdminApiError } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'
// A cold count of one board's 30 days runs about 45 seconds upstream.
export const maxDuration = 90

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const query = new URLSearchParams()
  for (const key of ['hours', 'board_id', 'user_id']) {
    const value = req.nextUrl.searchParams.get(key)
    if (value) query.set(key, value)
  }
  try {
    return NextResponse.json(
      await adminFetch<unknown>('GET', `/admin/data-flow?${query}`),
    )
  } catch (error) {
    if (error instanceof AdminApiError)
      return NextResponse.json(
        { error: error.message },
        { status: error.status },
      )
    throw error
  }
}
