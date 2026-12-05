import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, runCheck } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function POST(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  let body: unknown
  try {
    body = await req.json()
  } catch {
    return NextResponse.json({ error: 'invalid JSON body' }, { status: 400 })
  }
  const { job_id, check, model } = body as {
    job_id?: unknown
    check?: unknown
    model?: unknown
  }
  const jobId = Number(job_id)
  if (!Number.isInteger(jobId) || typeof check !== 'string' || !check) {
    return NextResponse.json(
      {
        error: {
          code: 'BAD_REQUEST',
          message: 'job_id (int) and check (string) required',
        },
      },
      { status: 400 },
    )
  }
  try {
    return NextResponse.json(
      await runCheck(
        jobId,
        check,
        typeof model === 'string' && model !== '' ? model : undefined,
      ),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
