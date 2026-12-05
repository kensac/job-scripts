import { NextRequest, NextResponse } from 'next/server'
import {
  adminErrorResponse,
  classifyAdminMail,
  revertAdminMailClassification,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

/** POST with {kind} corrects; POST with {revert:true} puts the model's
 *  reading back. Both append rather than edit, and both report which
 *  applications moved, because a reclassification changes a derived stage. */
export async function POST(
  req: NextRequest,
  ctx: { params: Promise<{ id: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const { id } = await ctx.params
  if (!/^\d+$/.test(id)) {
    return NextResponse.json({ error: 'bad id' }, { status: 400 })
  }
  let body: Record<string, unknown>
  try {
    body = (await req.json()) as Record<string, unknown>
  } catch {
    return NextResponse.json({ error: 'invalid JSON body' }, { status: 400 })
  }
  try {
    if (body.revert === true) {
      return NextResponse.json(await revertAdminMailClassification(Number(id)))
    }
    if (typeof body.kind !== 'string' || !body.kind) {
      return NextResponse.json({ error: 'kind is required' }, { status: 400 })
    }
    return NextResponse.json(
      await classifyAdminMail(Number(id), {
        kind: body.kind,
        company: typeof body.company === 'string' ? body.company : undefined,
        role_title:
          typeof body.role_title === 'string' ? body.role_title : undefined,
        note: typeof body.note === 'string' ? body.note : undefined,
      }),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
