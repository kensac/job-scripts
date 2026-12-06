import { NextRequest, NextResponse } from 'next/server'
import {
  adminErrorResponse,
  deleteUser,
  getAdminUserDetail,
  putUserGroups,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

function badId() {
  return NextResponse.json(
    { error: { code: 'BAD_ID', message: 'numeric id expected' } },
    { status: 400 },
  )
}

export async function GET(
  _req: NextRequest,
  ctx: { params: Promise<{ id: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied

  const { id } = await ctx.params
  if (!/^\d+$/.test(id)) return badId()
  try {
    return NextResponse.json(await getAdminUserDetail(Number(id)))
  } catch (e) {
    return adminErrorResponse(e)
  }
}

/** Set the person's stored groups: `{groups: string[]}`. */
export async function PUT(
  req: NextRequest,
  ctx: { params: Promise<{ id: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied

  const { id } = await ctx.params
  if (!/^\d+$/.test(id)) return badId()
  const body = (await req.json().catch(() => null)) as {
    groups?: unknown
  } | null
  const groups = body?.groups
  if (!Array.isArray(groups) || !groups.every((g) => typeof g === 'string')) {
    return NextResponse.json(
      {
        error: {
          code: 'BAD_GROUPS',
          message: 'groups must be a list of names',
        },
      },
      { status: 400 },
    )
  }
  try {
    return NextResponse.json(await putUserGroups(Number(id), groups))
  } catch (e) {
    return adminErrorResponse(e)
  }
}

/** Delete the person: their account stops working at once and a worker
 *  removes everything that is theirs. */
export async function DELETE(
  _req: NextRequest,
  ctx: { params: Promise<{ id: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied

  const { id } = await ctx.params
  if (!/^\d+$/.test(id)) return badId()
  try {
    return NextResponse.json(await deleteUser(Number(id)), { status: 202 })
  } catch (e) {
    return adminErrorResponse(e)
  }
}
