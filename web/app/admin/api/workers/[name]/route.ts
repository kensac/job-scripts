import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, forgetWorker } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function DELETE(
  _req: NextRequest,
  ctx: { params: Promise<{ name: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const { name } = await ctx.params
  try {
    return NextResponse.json(await forgetWorker(name))
  } catch (e) {
    return adminErrorResponse(e)
  }
}
