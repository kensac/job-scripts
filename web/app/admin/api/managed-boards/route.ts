import { NextRequest, NextResponse } from 'next/server'
import {
  AdminApiError,
  createManagedBoard,
  listManagedBoards,
  type ManagedBoardCreate,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const boards = await listManagedBoards()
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

export async function POST(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const body = (await req
    .json()
    .catch(() => null)) as Partial<ManagedBoardCreate> | null
  if (
    typeof body?.slug !== 'string' ||
    typeof body?.name !== 'string' ||
    typeof body?.prompt !== 'string' ||
    typeof body?.requested_model !== 'string'
  ) {
    return NextResponse.json(
      { error: 'slug, name, prompt and requested_model are required' },
      { status: 400 },
    )
  }
  try {
    const board = await createManagedBoard(body as ManagedBoardCreate)
    return NextResponse.json(board)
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
