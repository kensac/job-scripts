import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse } from '@/app/admin/lib/api'
import {
  listModelPrices,
  putModelPrice,
} from '@/app/admin/lib/api/model-prices'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { connectionRead } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    return NextResponse.json(
      await listModelPrices(connectionRead(req.nextUrl.searchParams)),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}

/** A rate the API accepts: a finite number, zero or more. */
function rate(v: unknown): v is number {
  return typeof v === 'number' && Number.isFinite(v) && v >= 0
}

function invalid(message: string): NextResponse {
  return NextResponse.json(
    { error: { code: 'INVALID_REQUEST', message } },
    { status: 400 },
  )
}

export async function PUT(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const body = (await req.json().catch(() => null)) as {
    model?: unknown
    rate_in_per_mtok?: unknown
    rate_out_per_mtok?: unknown
    rate_cached_in_per_mtok?: unknown
    note?: unknown
  } | null
  if (!body || typeof body.model !== 'string' || !body.model.trim())
    return invalid('name the model to price')
  const cached = body.rate_cached_in_per_mtok ?? null
  if (
    !rate(body.rate_in_per_mtok) ||
    !rate(body.rate_out_per_mtok) ||
    (cached !== null && !rate(cached))
  )
    return invalid(
      'each rate is a number of dollars per million tokens, zero or more',
    )
  if (body.note !== undefined && typeof body.note !== 'string')
    return invalid('the note is text')
  try {
    return NextResponse.json(
      await putModelPrice(body.model, {
        rate_in_per_mtok: body.rate_in_per_mtok,
        rate_out_per_mtok: body.rate_out_per_mtok,
        rate_cached_in_per_mtok: cached,
        note: body.note ?? '',
      }),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
