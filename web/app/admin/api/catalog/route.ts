import { NextRequest, NextResponse } from 'next/server'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import {
  adminErrorResponse,
  createFilterPreset,
  deleteFilterPreset,
  listFilterPresetsAdmin,
  resolveSourceRequest,
  updateFilterPreset,
} from '@/app/admin/lib/api'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

// The presets the Presets page lists. The requests inbox reads from
// `/api/source-requests`.
export async function GET() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    return NextResponse.json({ presets: await listFilterPresetsAdmin() })
  } catch (e) {
    return adminErrorResponse(e)
  }
}

export async function POST(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const body = (await req.json().catch(() => null)) as {
      op?: string
      [k: string]: unknown
    } | null
    if (!body?.op) {
      return NextResponse.json({ error: 'op required' }, { status: 400 })
    }
    switch (body.op) {
      case 'preset_create':
        return NextResponse.json(
          await createFilterPreset(
            body.preset as Parameters<typeof createFilterPreset>[0],
          ),
        )
      case 'preset_update':
        return NextResponse.json(
          await updateFilterPreset(
            body.id as string,
            body.patch as Parameters<typeof updateFilterPreset>[1],
          ),
        )
      case 'preset_delete':
        await deleteFilterPreset(body.id as string)
        return NextResponse.json({ ok: true })
      case 'request_resolve':
        await resolveSourceRequest(
          body.id as string,
          body.action as 'added' | 'dismissed',
          (body.note as string) ?? '',
        )
        return NextResponse.json({ ok: true })
      default:
        return NextResponse.json({ error: 'unknown op' }, { status: 400 })
    }
  } catch (e) {
    return adminErrorResponse(e)
  }
}
