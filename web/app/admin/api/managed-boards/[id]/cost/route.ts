import { NextRequest, NextResponse } from 'next/server'
import { AdminApiError, getManagedBoardCost } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(
  _req: NextRequest,
  { params }: { params: Promise<{ id: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const { id } = await params
  if (!/^\d+$/.test(id)) {
    return NextResponse.json({ error: 'numeric id expected' }, { status: 400 })
  }
  try {
    return NextResponse.json(await getManagedBoardCost(Number(id)))
  } catch (e) {
    if (e instanceof AdminApiError) {
      return NextResponse.json(
        { error: e.message, code: e.code },
        { status: e.status },
      )
    }
    throw e
  }
}
