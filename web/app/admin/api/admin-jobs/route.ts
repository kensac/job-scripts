import { NextRequest, NextResponse } from 'next/server'
import {
  AdminApiError,
  adminErrorResponse,
  closeAdminJob,
  patchAdminJob,
  reparseJob,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

// Fix a listing's data globally for all users.
export async function PATCH(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const body = (await req.json().catch(() => null)) as {
      job_id?: string
      company?: string
      title?: string
      locations?: string[]
      terms?: string[]
      active?: boolean
    } | null
    if (!body?.job_id) {
      return NextResponse.json({ error: 'job_id required' }, { status: 400 })
    }
    const { job_id, ...patch } = body
    await patchAdminJob(job_id, patch)
    return NextResponse.json({ ok: true })
  } catch (e) {
    return adminErrorResponse(e)
  }
}

// Queue a re-scrape and re-extraction of the posting, or (action: 'close')
// retire it for everyone.
export async function POST(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const body = (await req.json().catch(() => null)) as {
      job_id?: string
      action?: 'reparse' | 'close'
      reason?: string
    } | null
    if (!body?.job_id) {
      return NextResponse.json({ error: 'job_id required' }, { status: 400 })
    }
    if (body.action === 'close') {
      try {
        return NextResponse.json(
          await closeAdminJob(
            body.job_id,
            typeof body.reason === 'string'
              ? body.reason.slice(0, 500)
              : undefined,
          ),
        )
      } catch (e) {
        // An API without the endpoint answers 404; the page only offers
        // the verb when the reports envelope said it exists, so this is
        // the race between a redeploy and an open tab.
        if (e instanceof AdminApiError) {
          return NextResponse.json({ error: e.message }, { status: e.status })
        }
        throw e
      }
    }
    try {
      return NextResponse.json(await reparseJob(body.job_id))
    } catch (e) {
      // 409 IN_PROGRESS while an extract for this job is in flight
      // (job-scripts #403): the drawer shows it as a sentence, not a failure.
      if (e instanceof AdminApiError) {
        return NextResponse.json(
          { error: e.message, code: e.code },
          { status: e.status },
        )
      }
      throw e
    }
  } catch (e) {
    return adminErrorResponse(e)
  }
}
