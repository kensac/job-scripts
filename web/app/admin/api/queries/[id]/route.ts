import { NextResponse } from 'next/server'
import {
  adminErrorResponse,
  getJobTimeline,
  getQuery,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(
  _req: Request,
  { params }: { params: Promise<{ id: string }> },
) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const { id } = await params
    const query = await getQuery(Number(id))
    if (!query) {
      return NextResponse.json({ error: 'not found' }, { status: 404 })
    }
    const timeline = query.url ? await getJobTimeline(query.url) : []
    return NextResponse.json({ query, timeline })
  } catch (e) {
    return adminErrorResponse(e)
  }
}
