import { NextRequest, NextResponse } from 'next/server'
import {
  adminErrorResponse,
  createAdminView,
  listAdminViews,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

// Saved views for the admin's own account: the tracker's /user/views rows
// keyed by page. Errors pass through with their status so the store can
// read a 404 (an older deploy) and a 409 (a duplicate name) for what they
// are.
export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  const page = req.nextUrl.searchParams.get('page') ?? ''
  try {
    return NextResponse.json({ views: await listAdminViews(page) })
  } catch (err) {
    return adminErrorResponse(err)
  }
}

export async function POST(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  let body: unknown
  try {
    body = await req.json()
  } catch {
    return NextResponse.json({ error: 'invalid JSON body' }, { status: 400 })
  }
  const b = body as {
    page?: unknown
    name?: unknown
    state?: unknown
    is_default?: unknown
  }
  if (typeof b.page !== 'string' || typeof b.name !== 'string') {
    return NextResponse.json(
      { error: 'page and name are required' },
      { status: 400 },
    )
  }
  try {
    return NextResponse.json(
      await createAdminView({
        page: b.page,
        name: b.name,
        state: b.state ?? {},
        is_default: b.is_default === true,
      }),
      { status: 201 },
    )
  } catch (err) {
    return adminErrorResponse(err)
  }
}
