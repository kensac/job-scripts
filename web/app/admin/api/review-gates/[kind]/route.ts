import { NextRequest, NextResponse } from 'next/server'
import { adminFetch, AdminApiError } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(
  req: NextRequest,
  { params }: { params: Promise<{ kind: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const { kind } = await params
  if (kind !== 'report')
    return NextResponse.json({ error: 'Unknown resource' }, { status: 404 })
  const query = new URLSearchParams()
  for (const key of ['days', 'user', 'managed_board_id', 'filter_id']) {
    const value = req.nextUrl.searchParams.get(key)
    if (value !== null) query.set(key, value)
  }
  try {
    return NextResponse.json(
      await adminFetch<unknown>('GET', `/admin/review-gates/${kind}?${query}`),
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
