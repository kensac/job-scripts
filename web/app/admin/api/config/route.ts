import { NextRequest, NextResponse } from 'next/server'
import {
  AdminApiError,
  adminErrorResponse,
  getAdminConfig,
  putAdminConfig,
  putSignupsEnabled,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET() {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    // Both halves travel: the values, and the `keys` registry the
    // tunables list renders from (type, help, choices per key).
    const { config, keys } = await getAdminConfig()
    return NextResponse.json({ config, keys })
  } catch (e) {
    return adminErrorResponse(e)
  }
}

export async function PUT(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const body = (await req.json().catch(() => null)) as {
      signups_enabled?: boolean
      key?: string
      value?: unknown
    } | null
    if (typeof body?.signups_enabled === 'boolean') {
      await putSignupsEnabled(body.signups_enabled)
      return NextResponse.json({ ok: true })
    }
    // The generic shape for every other tunable: {key, value}, passed
    // through whole. The API is the validator (400 INVALID_VALUE with a
    // reason per key), and the admin is looking at the field that sent it,
    // so the refusal travels back verbatim.
    if (typeof body?.key === 'string' && body.key.trim() !== '') {
      try {
        const saved = await putAdminConfig(body.key, body.value)
        return NextResponse.json({ ok: true, ...saved })
      } catch (e) {
        // 400 is the key validator speaking (INVALID_VALUE, UNKNOWN_KEY) and
        // its message is shown verbatim. 422 is pydantic refusing the shape
        // BEFORE the key validator saw it (a non-numeric string against
        // `value: bool | int | list[str]`), whose payload is a validation
        // blob, not a sentence; it gets a short sentence of ours instead of
        // leaking as a generic 500.
        if (
          e instanceof AdminApiError &&
          (e.status === 400 || e.status === 422)
        ) {
          return NextResponse.json(
            {
              error:
                e.status === 422 ? 'not a value this key can take' : e.message,
            },
            { status: 400 },
          )
        }
        throw e
      }
    }
    return NextResponse.json(
      { error: 'signups_enabled boolean or {key, value} required' },
      { status: 400 },
    )
  } catch (e) {
    return adminErrorResponse(e)
  }
}
