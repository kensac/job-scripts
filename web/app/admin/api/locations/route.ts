import { NextRequest, NextResponse } from 'next/server'
import {
  AdminApiError,
  adminErrorResponse,
  listAdminLocations,
  putAdminLocation,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import {
  adminErrorOrNotDeployed,
  connectionRead,
} from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const sp = req.nextUrl.searchParams
    return NextResponse.json(
      await listAdminLocations({
        q: sp.get('q') ?? undefined,
        unplaced: sp.get('unplaced') === 'true',
        ...connectionRead(sp),
      }),
    )
  } catch (e) {
    return adminErrorOrNotDeployed(e)
  }
}

export async function PUT(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const body = (await req.json().catch(() => null)) as {
      text?: string
      country?: string | null
      region?: string | null
      city?: string | null
      remote?: boolean
      places?: Array<{ country?: unknown; region?: unknown; city?: unknown }>
    } | null
    if (typeof body?.text !== 'string' || body.text === '') {
      return NextResponse.json(
        { error: 'a location text to correct is required' },
        { status: 400 },
      )
    }
    try {
      await putAdminLocation(body.text, {
        country: body.country ?? null,
        region: body.region ?? null,
        city: body.city ?? null,
        remote: body.remote === true,
        ...(Array.isArray(body.places)
          ? {
              places: body.places
                .filter(
                  (
                    pl,
                  ): pl is {
                    country: string
                    region?: string
                    city?: string
                  } => typeof pl?.country === 'string' && pl.country !== '',
                )
                .slice(0, 20),
            }
          : {}),
      })
      return NextResponse.json({ ok: true })
    } catch (e) {
      // A 400 carries the API's own validation sentence (ISO-2 country,
      // US/CA region codes); it travels back verbatim.
      if (e instanceof AdminApiError && e.status === 400) {
        return NextResponse.json({ error: e.message }, { status: 400 })
      }
      throw e
    }
  } catch (e) {
    return adminErrorResponse(e)
  }
}
