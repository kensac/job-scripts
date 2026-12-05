import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, getJobResponses } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const url = req.nextUrl.searchParams.get('url')
    if (!url) {
      return NextResponse.json({ error: 'url required' }, { status: 400 })
    }
    return NextResponse.json({ responses: await getJobResponses(url) })
  } catch (e) {
    return adminErrorResponse(e)
  }
}
