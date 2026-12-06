import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, setTaskModel } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function PUT(
  req: NextRequest,
  ctx: { params: Promise<{ purpose: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied

  const { purpose } = await ctx.params
  const body = (await req.json()) as {
    model?: string | null
    reason?: string
    acknowledge_cost?: boolean
  }
  // An explicit null clears the override; undefined is a malformed request and
  // must not be silently treated as a clear.
  if (!('model' in body)) {
    return NextResponse.json(
      { error: { code: 'BAD_REQUEST', message: 'model is required' } },
      { status: 400 },
    )
  }
  try {
    return NextResponse.json(
      await setTaskModel(
        purpose,
        body.model ?? null,
        body.reason,
        body.acknowledge_cost === true,
      ),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
