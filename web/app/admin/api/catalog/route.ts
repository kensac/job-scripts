import { NextRequest, NextResponse } from 'next/server'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import {
  adminErrorResponse,
  createAdminSource,
  createFilterPreset,
  deleteFilterPreset,
  listFilterPresetsAdmin,
  listSourceRequestsAdmin,
  patchAdminSource,
  resolveSourceRequest,
  updateFilterPreset,
  upsertSourceGroup,
} from '@/app/admin/lib/api'

/** The newest requests this route carries beside the presets; the
 * Requests tab reads the whole inbox from `/api/source-requests`. */
const REQUESTS_FIRST = 50

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

// One catalog endpoint multiplexing the admin CRUD calls the Catalog page
// needs; the `op` discriminator keeps the client dead simple.
export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const status = (req.nextUrl.searchParams.get('requests') ?? 'open') as
      'open' | 'added' | 'dismissed' | 'all'
    // Each half rides along only when asked for: the Sources page reads
    // this route for a request COUNT and was paying for the full preset
    // list, and the Presets page was the mirror image, fetching the
    // requests inbox to get presets.
    const wantPresets = req.nextUrl.searchParams.get('presets') !== '0'
    const wantRequests = req.nextUrl.searchParams.get('requests') !== '0'
    const [presets, requestsPage] = await Promise.all([
      wantPresets ? listFilterPresetsAdmin() : Promise.resolve([]),
      wantRequests
        ? listSourceRequestsAdmin(status, REQUESTS_FIRST)
        : Promise.resolve(null),
    ])
    return NextResponse.json({
      presets,
      requests: requestsPage?.nodes ?? [],
      requests_has_more: requestsPage?.page_info.has_next_page ?? false,
      ...(typeof requestsPage?.total_count === 'number'
        ? { requests_total: requestsPage.total_count }
        : {}),
    })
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
      case 'source_create':
        await createAdminSource(
          body.name as string,
          body.listings_url as string,
          {},
          (body.active as boolean) ?? true,
        )
        return NextResponse.json({ ok: true })
      case 'source_patch':
        await patchAdminSource(
          body.name as string,
          body.patch as { listings_url?: string; active?: boolean },
        )
        return NextResponse.json({ ok: true })
      case 'group_upsert':
        await upsertSourceGroup(
          body.name as string,
          body.members as string[],
          body.description as string | undefined,
        )
        return NextResponse.json({ ok: true })
      default:
        return NextResponse.json({ error: 'unknown op' }, { status: 400 })
    }
  } catch (e) {
    return adminErrorResponse(e)
  }
}
