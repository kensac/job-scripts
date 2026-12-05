import { NextRequest, NextResponse } from 'next/server'
import {
  AdminApiError,
  adminErrorResponse,
  cancelAdminTasks,
  listAdminTasks,
  type AdminQueueTask,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { firstParam, type Connection } from '@/app/admin/lib/connection'

/** `/admin/tasks` returns at most this many rows a request. */
const TASKS_MAX_PAGE = 500

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const sp = req.nextUrl.searchParams
    // The page reads a connection. The API pages by id (`before_id`, the
    // last row's id), which is already a keyset cursor, so it passes
    // through as `after` and comes back as `end_cursor`.
    const { rows, has_more, ...envelope } = await listAdminTasks({
      status: sp.get('status') ?? undefined,
      kind: sp.get('kind') ?? undefined,
      source: sp.get('source') ?? undefined,
      worker: sp.get('worker') ?? undefined,
      user: sp.get('user') ?? undefined,
      beforeId: sp.get('after') ?? undefined,
      limit: firstParam(sp, TASKS_MAX_PAGE),
    })
    const connection: Connection<AdminQueueTask> = {
      nodes: rows,
      page_info: {
        end_cursor: has_more ? (rows.at(-1)?.id ?? null) : null,
        has_next_page: has_more,
      },
    }
    return NextResponse.json({ ...envelope, ...connection })
  } catch (e) {
    return adminErrorResponse(e)
  }
}

// Bulk cancel: one request for many task ids; the API sweeps pending
// chunks of a cancelled parent and publishes events per task.
export async function POST(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    let body: unknown
    try {
      body = await req.json()
    } catch {
      return NextResponse.json({ error: 'invalid JSON body' }, { status: 400 })
    }
    const {
      ids: rawIds,
      kind,
      source,
      status,
    } = body as {
      ids?: unknown
      kind?: unknown
      source?: unknown
      status?: unknown
    }
    // Selector cancel: everything matching the intersection, one call,
    // loaded or not. The API refuses an empty selection (NO_SELECTION) and
    // a non-cancellable status (NOT_CANCELLABLE) with its own sentences.
    const selector = {
      ...(typeof kind === 'string' && kind !== '' ? { kind } : {}),
      ...(typeof source === 'string' && source !== '' ? { source } : {}),
      ...(typeof status === 'string' && status !== '' ? { status } : {}),
    }
    if (!Array.isArray(rawIds)) {
      if (Object.keys(selector).length === 0) {
        return NextResponse.json(
          { error: 'expected ids, or a kind/source/status selector' },
          { status: 400 },
        )
      }
      try {
        return NextResponse.json(await cancelAdminTasks(selector))
      } catch (e) {
        if (e instanceof AdminApiError && e.status === 400) {
          return NextResponse.json({ error: e.message }, { status: 400 })
        }
        throw e
      }
    }
    const all = Array.from(
      new Set(
        rawIds
          .map((v) => Number(v))
          .filter((n) => Number.isInteger(n) && n > 0),
      ),
    )
    // The API takes up to 500 ids per request now (f73e465).
    const ids = all.slice(0, 500)
    if (ids.length === 0) {
      return NextResponse.json({ error: 'no valid ids' }, { status: 400 })
    }
    // The cap is part of the answer: a select-all that silently cancels a
    // slice misreports what happened. `capped_from` says the request was
    // larger, and the UI repeats it to the person.
    return NextResponse.json({
      ...(await cancelAdminTasks({ ids })),
      ...(all.length > ids.length ? { capped_from: all.length } : {}),
    })
  } catch (e) {
    return adminErrorResponse(e)
  }
}
