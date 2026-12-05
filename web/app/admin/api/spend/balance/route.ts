import { NextResponse } from 'next/server'
import { adminErrorResponse, getProviderBalances } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

/**
 * Each provider's reported spend and derived money left, fetched apart
 * from the ledger like the provider bill: the provider reads can be slow
 * or refused. A 404 from an API predating the endpoint travels through
 * as 404, which hides the panel.
 */
export async function GET() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    return NextResponse.json(await getProviderBalances())
  } catch (e) {
    return adminErrorResponse(e)
  }
}
