import { NextResponse } from 'next/server'
import { adminErrorResponse, listTaskModels } from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    return NextResponse.json(await listTaskModels())
  } catch (e) {
    return adminErrorResponse(e)
  }
}
