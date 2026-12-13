import { NextResponse } from 'next/server'
import { AdminApiError, adminErrorResponse } from '@/app/admin/lib/api'
import { firstParam } from '@/app/admin/lib/connection'
import { LEDGER_STEP } from '@/app/admin/lib/ledger-step'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

/**
 * A numeric query parameter clamped to [min, max]. Absent or unparseable
 * input falls back, so the API never receives NaN.
 */
export function numberParam(
  params: URLSearchParams,
  name: string,
  fallback: number,
  min: number,
  max = Infinity,
): number {
  const raw = params.get(name)
  const n = raw === null || raw.trim() === '' ? fallback : Number(raw)
  return Math.min(max, Math.max(min, Number.isFinite(n) ? n : fallback))
}

/**
 * The connection read a page sent: its `first`, bounded by the ledger step
 * (the most any list page asks for), and the cursor it follows.
 */
export function connectionRead(params: URLSearchParams): {
  first: number
  after: string | null
} {
  return {
    first: firstParam(params, LEDGER_STEP),
    after: params.get('after') || null,
  }
}

/** Tri-state: absent means "either", not false. */
export function booleanParam(
  params: URLSearchParams,
  name: string,
): boolean | undefined {
  const raw = params.get(name)
  if (raw === 'true') return true
  if (raw === 'false') return false
  return undefined
}

/**
 * The API answers 404 for an endpoint its current deploy does not serve yet;
 * the pages render that as a state instead of an error.
 */
export function adminErrorOrNotDeployed(e: unknown): NextResponse {
  if (e instanceof AdminApiError && e.status === 404) {
    return NextResponse.json(
      { error: { code: 'NOT_DEPLOYED' } },
      { status: 404 },
    )
  }
  return adminErrorResponse(e)
}

/**
 * A route about one task, under `/admin/api/tasks/[id]`: the admin guard,
 * the task id from the path (400 when it is not one), and the API's answer
 * to `call`, or its refusal with the API's code and message.
 */
export async function taskRoute(
  ctx: { params: Promise<{ id: string }> },
  call: (taskId: number) => Promise<unknown>,
  init?: { status: number },
): Promise<NextResponse> {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const taskId = Number((await ctx.params).id)
  if (!Number.isInteger(taskId) || taskId < 1) {
    return NextResponse.json({ error: 'invalid task id' }, { status: 400 })
  }
  try {
    return NextResponse.json(await call(taskId), init)
  } catch (e) {
    return adminErrorResponse(e)
  }
}
