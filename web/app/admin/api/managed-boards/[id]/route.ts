import { NextRequest, NextResponse } from 'next/server'
import {
  AdminApiError,
  getManagedBoard,
  patchManagedBoard,
  type ManagedBoardPatch,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

function parseId(raw: string): number | null {
  return /^\d+$/.test(raw) ? Number(raw) : null
}

export async function GET(
  _req: NextRequest,
  { params }: { params: Promise<{ id: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const id = parseId((await params).id)
  if (id === null) {
    return NextResponse.json({ error: 'numeric id expected' }, { status: 400 })
  }
  try {
    return NextResponse.json(await getManagedBoard(id))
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

export async function PATCH(
  req: NextRequest,
  { params }: { params: Promise<{ id: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const id = parseId((await params).id)
  if (id === null) {
    return NextResponse.json({ error: 'numeric id expected' }, { status: 400 })
  }
  const body = (await req
    .json()
    .catch(() => null)) as Partial<ManagedBoardPatch> | null
  if (typeof body?.expected_revision !== 'number') {
    return NextResponse.json(
      { error: 'expected_revision is required' },
      { status: 400 },
    )
  }
  try {
    // 409 here is the API saying the stored board moved since the caller
    // last read it (optimistic concurrency); it passes through with the
    // API's own message so the editor can refuse to overwrite it rather
    // than retry or merge.
    return NextResponse.json(
      await patchManagedBoard(id, body as ManagedBoardPatch),
    )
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
