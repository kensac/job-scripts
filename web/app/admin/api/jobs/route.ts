import { NextRequest, NextResponse } from 'next/server'
import { adminErrorResponse, listJobs } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { connectionRead } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

/**
 * A single direction or a comma-separated list matching a multi-key sort=.
 * Each entry must be a real direction or the whole param is dropped rather
 * than half-forwarded.
 */
function sortDirections(raw: string | null): string | undefined {
  if (!raw) return undefined
  return raw.split(',').every((d) => d === 'asc' || d === 'desc')
    ? raw
    : undefined
}

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const sp = req.nextUrl.searchParams
    return NextResponse.json(
      await listJobs({
        q: sp.get('q') ?? undefined,
        config: sp.get('config') ?? undefined,
        verdict: sp.get('verdict') ?? undefined,
        sources: sp.get('sources') ?? undefined,
        sort: sp.get('sort') ?? undefined,
        dir: sortDirections(sp.get('dir')),
        ...connectionRead(sp),
      }),
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
