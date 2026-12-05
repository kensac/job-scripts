import { NextRequest, NextResponse } from 'next/server'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import {
  AdminApiError,
  adminErrorResponse,
  deleteGroupBudget,
  listGroupBudgets,
  putGroupBudget,
} from '@/app/admin/lib/api'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    return NextResponse.json(await listGroupBudgets())
  } catch (e) {
    return adminErrorResponse(e)
  }
}

export async function PUT(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const body = (await req.json().catch(() => null)) as {
      group_name?: string
      weekly_token_budget?: number | null
      allowed_models?: string[] | null
    } | null
    if (!body?.group_name) {
      return NextResponse.json(
        { error: 'group_name required' },
        { status: 400 },
      )
    }
    const budget = body.weekly_token_budget
    if (
      budget !== null &&
      (!Number.isInteger(budget) || (budget as number) < 0)
    ) {
      return NextResponse.json(
        { error: 'weekly_token_budget must be a non-negative integer or null' },
        { status: 400 },
      )
    }
    const allowed =
      body.allowed_models === null || Array.isArray(body.allowed_models)
        ? body.allowed_models
        : undefined
    try {
      await putGroupBudget(body.group_name, budget ?? null, allowed)
    } catch (e) {
      // Surface UNKNOWN_MODEL (typos) with the API's message intact.
      if (e instanceof AdminApiError && e.status === 400) {
        return NextResponse.json(
          { error: e.message, code: e.code },
          { status: 400 },
        )
      }
      throw e
    }
    return NextResponse.json({ ok: true })
  } catch (e) {
    return adminErrorResponse(e)
  }
}

export async function DELETE(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const body = (await req.json().catch(() => null)) as {
      group_name?: string
    } | null
    if (!body?.group_name) {
      return NextResponse.json(
        { error: 'group_name required' },
        { status: 400 },
      )
    }
    await deleteGroupBudget(body.group_name)
    return NextResponse.json({ ok: true })
  } catch (e) {
    return adminErrorResponse(e)
  }
}
