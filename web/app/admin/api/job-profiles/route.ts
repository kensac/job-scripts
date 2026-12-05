import { NextResponse } from 'next/server'
import {
  AdminApiError,
  getJobProfileReport,
  runJobProfiles,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

function failure(error: unknown) {
  if (error instanceof AdminApiError) {
    return NextResponse.json(
      { error: error.message, code: error.code },
      { status: error.status },
    )
  }
  throw error
}

export async function GET() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    return NextResponse.json(await getJobProfileReport())
  } catch (error) {
    return failure(error)
  }
}

export async function POST() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    return NextResponse.json(await runJobProfiles())
  } catch (error) {
    return failure(error)
  }
}
