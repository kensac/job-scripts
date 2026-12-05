import { NextRequest, NextResponse } from 'next/server'
import {
  adminErrorResponse,
  deleteAdminView,
  updateAdminView,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function PATCH(
  req: NextRequest,
  { params }: { params: Promise<{ id: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const { id } = await params
  let body: unknown
  try {
    body = await req.json()
  } catch {
    return NextResponse.json({ error: 'invalid JSON body' }, { status: 400 })
  }
  const b = (body ?? {}) as Record<string, unknown>
  const patch: Record<string, unknown> = {}
  if (typeof b.name === 'string') patch.name = b.name
  if (b.state !== undefined) patch.state = b.state
  if (typeof b.is_default === 'boolean') patch.is_default = b.is_default
  if (typeof b.position === 'number') patch.position = b.position
  try {
    return NextResponse.json((await updateAdminView(id, patch)) ?? { ok: true })
  } catch (err) {
    return adminErrorResponse(err)
  }
}

export async function DELETE(
  _req: NextRequest,
  { params }: { params: Promise<{ id: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const { id } = await params
  try {
    return NextResponse.json((await deleteAdminView(id)) ?? { ok: true })
  } catch (err) {
    return adminErrorResponse(err)
  }
}
