import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, getProviderCosts } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { numberParam } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

/**
 * The provider's own billing for the window, fetched apart from the
 * ledger on purpose: the provider call can be slow or refused, and the
 * spend page must never wait on it or fail with it. A 404 from an API
 * predating the endpoint travels through as 404, which hides the panel.
 */
export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied

  const days = numberParam(req.nextUrl.searchParams, 'days', 30, 1, 365)
  try {
    return NextResponse.json(await getProviderCosts(days))
  } catch (e) {
    return adminErrorResponse(e)
  }
}
