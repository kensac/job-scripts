import { NextRequest, NextResponse } from 'next/server'
import { AdminApiError, runManagedBoard } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function POST(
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
    return NextResponse.json(await runManagedBoard(Number(id)))
  } catch (e) {
    // 409 here is a different claim than the PATCH one: this board
    // already has a run in flight. The API's own sentence travels through
    // either way rather than a generic "could not run".
    if (e instanceof AdminApiError) {
      return NextResponse.json(
        { error: e.message, code: e.code },
        { status: e.status },
      )
    }
    throw e
  }
}
