import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, revokeInvite } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function DELETE(
  _req: NextRequest,
  ctx: { params: Promise<{ pk: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const { pk } = await ctx.params
  try {
    return NextResponse.json(await revokeInvite(pk))
  } catch (e) {
    return adminErrorResponse(e)
  }
}
