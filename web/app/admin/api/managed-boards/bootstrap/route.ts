import { NextResponse } from 'next/server'
import { AdminApiError, bootstrapManagedBoards } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

/** Idempotent: safe to call more than once. Returns every managed board
 *  that exists afterward. */
export async function POST() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const boards = await bootstrapManagedBoards()
    return NextResponse.json({ boards })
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
