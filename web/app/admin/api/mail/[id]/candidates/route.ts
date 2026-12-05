import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, getAdminMailCandidates } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(
  req: NextRequest,
  ctx: { params: Promise<{ id: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const { id } = await ctx.params
  if (!/^\d+$/.test(id)) {
    return NextResponse.json({ error: 'bad id' }, { status: 400 })
  }
  try {
    return NextResponse.json(
      await getAdminMailCandidates(
        Number(id),
        req.nextUrl.searchParams.get('q') ?? undefined,
      ),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
