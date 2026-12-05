import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, setMailMatch } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

/**
 * Manual override. Appends a match rather than editing one, so the
 * matcher's own attempt stays readable underneath it.
 */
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
  let body: { application_id?: unknown; outcome?: unknown }
  try {
    body = (await req.json()) as {
      application_id?: unknown
      outcome?: unknown
    }
  } catch {
    return NextResponse.json({ error: 'invalid JSON body' }, { status: 400 })
  }
  const raw = body.application_id
  // Null is meaningful: it records "no application", not "unset".
  const applicationId =
    raw === null ? null : typeof raw === 'number' ? raw : undefined
  if (applicationId === undefined) {
    return NextResponse.json(
      { error: 'application_id must be a number or null' },
      { status: 400 },
    )
  }
  // WHICH no-match this is. Dropping it here made the API fall back to
  // its default of no_application_found, so a correction that said
  // "belongs to no application" recorded the opposite: a matcher failure,
  // which the unmatched predicate puts straight back in the queue. The UI
  // reported success the whole time.
  const outcome =
    body.outcome === 'not_an_application' ||
    body.outcome === 'no_application_found'
      ? body.outcome
      : undefined
  if (body.outcome !== undefined && outcome === undefined) {
    return NextResponse.json(
      { error: 'outcome must be not_an_application or no_application_found' },
      { status: 400 },
    )
  }
  try {
    return NextResponse.json(
      await setMailMatch(Number(id), applicationId, outcome),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
