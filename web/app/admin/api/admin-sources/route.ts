import { NextRequest, NextResponse } from 'next/server'
import {
  AdminApiError,
  adminErrorResponse,
  createAdminSource,
  deleteAdminSource,
  deleteSourceGroup,
  getAdminSource,
  getAdminSourceCounts,
  listAdminSourceNames,
  listAdminSources,
  listScreenedPostings,
  listSourceGroupsAdmin,
  patchAdminSource,
  previewSourcePattern,
  startIngest,
  switchAdminSources,
  upsertSourceGroup,
} from '@/app/admin/lib/api'
import { requireJobScriptsAdmin } from '@/app/admin/lib/guard'
import { numberParam } from '@/app/admin/api/route-helpers'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

export async function GET(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    return await getSources(req)
  } catch (e) {
    return NextResponse.json(
      { error: 'Could not load sources or source bundles.' },
      { status: e instanceof AdminApiError ? e.status : 502 },
    )
  }
}

async function getSources(req: NextRequest) {
  const params = req.nextUrl.searchParams
  // Bundles alone, for surfaces that only want preset vocabularies (the
  // Responses source filter): the full 751-row source list has no
  // business riding along with 14 name lists.
  if (params.get('only') === 'groups') {
    return NextResponse.json({
      groups: await listSourceGroupsAdmin(),
    })
  }

  // Names alone, for filter vocabularies (the Jobs, Catalog and Queue
  // source filters).
  if (params.get('only') === 'names') {
    return NextResponse.json({ names: await listAdminSourceNames() })
  }

  // Counts and pull health, for the dashboard.
  if (params.get('only') === 'counts') {
    return NextResponse.json(await getAdminSourceCounts())
  }

  // One stored row, every column: the edit drawer reads title_pattern here
  // because the list does not carry it. 404 passes through as
  // NOT_FOUND (unknown name, or a deploy predating the endpoint).
  const row = params.get('row')
  if (row) {
    try {
      return NextResponse.json(await getAdminSource(row))
    } catch (e) {
      if (e instanceof AdminApiError && e.status === 404) {
        return NextResponse.json(
          { error: { code: 'NOT_FOUND' } },
          { status: 404 },
        )
      }
      throw e
    }
  }

  // One source's screened postings (#323): what the board lists that its
  // title pattern did not admit. Not-deployed renders as a state.
  const screenedOf = params.get('screened')
  if (screenedOf) {
    try {
      return NextResponse.json(
        await listScreenedPostings(
          screenedOf,
          numberParam(params, 'limit', 20, 1, 500),
          numberParam(params, 'offset', 0, 0),
        ),
      )
    } catch (e) {
      if (e instanceof AdminApiError && e.status === 404) {
        return NextResponse.json(
          { error: { code: 'NOT_DEPLOYED' } },
          { status: 404 },
        )
      }
      throw e
    }
  }

  const [list, groups] = await Promise.all([
    listAdminSources(),
    // Both lists must load before the catalog can describe bundle membership.
    listSourceGroupsAdmin(),
  ])
  return NextResponse.json({ ...list, groups })
}

/**
 * A create or patch the API refused, shown to the admin looking at the form.
 * 400 is the API's validator (a Lever board with no company, a pattern that
 * will not compile) and its reason is shown verbatim. 422 is pydantic refusing
 * the shape before that validator ran (garbage where an int goes); its payload
 * is a validation blob, so it gets a short sentence instead of leaking as a 500.
 */
function fieldRefusal(e: unknown): NextResponse {
  if (e instanceof AdminApiError && (e.status === 400 || e.status === 422)) {
    return NextResponse.json(
      {
        error: e.status === 422 ? 'not a value this field can take' : e.message,
      },
      { status: 400 },
    )
  }
  throw e
}

export async function POST(req: NextRequest) {
  const denied = await requireJobScriptsAdmin()
  if (denied) return denied
  try {
    const body = (await req.json().catch(() => null)) as {
      op?: string
      name?: string
      listings_url?: string
      description?: string
      company?: string
      title_pattern?: string
      active?: boolean
      members?: string[]
      sources?: string[]
      force?: boolean
      kind?: string
      group?: string
      names?: string[]
      /** unknown on purpose: raw input travels through so a bad value comes
       *  back as the API's own refusal, not a silent drop here. */
      ingest_interval_hours?: unknown
      pull_cap_hours?: unknown
    } | null
    switch (body?.op) {
      case 'create':
        if (!body.name?.trim() || !body.listings_url?.trim()) {
          return NextResponse.json(
            { error: 'name and listings_url required' },
            { status: 400 },
          )
        }
        try {
          await createAdminSource(body.name.trim(), body.listings_url.trim(), {
            description: body.description,
            company: body.company,
            title_pattern: body.title_pattern,
            ...(body.ingest_interval_hours !== undefined
              ? {
                  ingest_interval_hours: body.ingest_interval_hours as number,
                }
              : {}),
            ...(body.pull_cap_hours !== undefined
              ? { pull_cap_hours: body.pull_cap_hours as number | null }
              : {}),
          })
        } catch (e) {
          return fieldRefusal(e)
        }
        return NextResponse.json({ ok: true })
      case 'patch': {
        if (!body.name?.trim()) {
          return NextResponse.json({ error: 'name required' }, { status: 400 })
        }
        const patch: Parameters<typeof patchAdminSource>[1] = {}
        if (typeof body.listings_url === 'string') {
          patch.listings_url = body.listings_url
        }
        if (typeof body.active === 'boolean') patch.active = body.active
        if (typeof body.description === 'string') {
          patch.description = body.description
        }
        if (typeof body.company === 'string') patch.company = body.company
        if (typeof body.title_pattern === 'string') {
          patch.title_pattern = body.title_pattern
        }
        if (body.ingest_interval_hours !== undefined) {
          // Presence, not typeof: filtering out a non-number here would
          // silently drop it, and the refusal belongs to the API.
          patch.ingest_interval_hours = body.ingest_interval_hours as number
        }
        if (body.pull_cap_hours !== undefined) {
          patch.pull_cap_hours = body.pull_cap_hours as number | null
        }
        try {
          await patchAdminSource(body.name.trim(), patch)
        } catch (e) {
          return fieldRefusal(e)
        }
        return NextResponse.json({ ok: true })
      }
      case 'group_upsert':
        if (!body.name?.trim() || !Array.isArray(body.members)) {
          return NextResponse.json(
            { error: 'name and members required' },
            { status: 400 },
          )
        }
        await upsertSourceGroup(
          body.name.trim(),
          body.members,
          body.description,
        )
        return NextResponse.json({ ok: true })
      case 'delete': {
        if (!body.name?.trim()) {
          return NextResponse.json({ error: 'name required' }, { status: 400 })
        }
        try {
          const r = await deleteAdminSource(
            body.name.trim(),
            body.force === true,
          )
          // A refusal (still attached) is information, not an error page: the
          // 409 carries the counts so the UI can spell out the consequence.
          if ('blocked' in r) return NextResponse.json(r, { status: 409 })
          return NextResponse.json(r)
        } catch (e) {
          if (e instanceof AdminApiError && e.status === 404) {
            return NextResponse.json(
              { error: 'source deletion is not deployed yet' },
              { status: 404 },
            )
          }
          throw e
        }
      }
      case 'pattern_preview': {
        if (!body.name?.trim() || typeof body.title_pattern !== 'string') {
          return NextResponse.json(
            { error: 'name and title_pattern required' },
            { status: 400 },
          )
        }
        try {
          return NextResponse.json(
            await previewSourcePattern(body.name.trim(), body.title_pattern),
          )
        } catch (e) {
          // BAD_TITLE_PATTERN carries the regex engine's own complaint,
          // which is exactly what the person editing the pattern needs.
          if (e instanceof AdminApiError && e.status === 400) {
            return NextResponse.json({ error: e.message }, { status: 400 })
          }
          if (e instanceof AdminApiError && e.status === 404) {
            return NextResponse.json(
              { error: 'pattern preview is not deployed yet' },
              { status: 404 },
            )
          }
          throw e
        }
      }
      case 'switch': {
        if (
          typeof body.active !== 'boolean' &&
          body.ingest_interval_hours === undefined
        ) {
          return NextResponse.json(
            { error: 'active or ingest_interval_hours required' },
            { status: 400 },
          )
        }
        try {
          // The result travels whole: the page reports selected AND changed,
          // because a row already at the asked-for values was not changed.
          return NextResponse.json(
            await switchAdminSources({
              ...(typeof body.active === 'boolean'
                ? { active: body.active }
                : {}),
              ...(body.ingest_interval_hours !== undefined
                ? {
                    ingest_interval_hours: body.ingest_interval_hours as number,
                  }
                : {}),
              kind: body.kind,
              group: body.group,
              names: body.names,
            }),
          )
        } catch (e) {
          // NO_SELECTION (400) and an unknown group (404) both carry their
          // reason, and the admin is looking at the control that sent them.
          if (
            e instanceof AdminApiError &&
            (e.status === 400 || e.status === 404)
          ) {
            return NextResponse.json({ error: e.message }, { status: e.status })
          }
          throw e
        }
      }
      case 'group_delete':
        if (!body.name?.trim()) {
          return NextResponse.json({ error: 'name required' }, { status: 400 })
        }
        await deleteSourceGroup(body.name.trim())
        return NextResponse.json({ ok: true })
      case 'ingest':
        try {
          return NextResponse.json(
            await startIngest(
              Array.isArray(body.sources) && body.sources.length > 0
                ? body.sources
                : undefined,
            ),
          )
        } catch (e) {
          // 409 IN_PROGRESS: every board named already has a pull in
          // flight; the detail carries them and the page says so.
          if (e instanceof AdminApiError && e.status === 409) {
            const d = e.detail as { detail?: { in_flight?: unknown } } | null
            return NextResponse.json(
              {
                error: e.message,
                code: e.code,
                in_flight: Array.isArray(d?.detail?.in_flight)
                  ? d?.detail?.in_flight
                  : [],
              },
              { status: 409 },
            )
          }
          throw e
        }
      default:
        return NextResponse.json({ error: 'unknown op' }, { status: 400 })
    }
  } catch (e) {
    return adminErrorResponse(e)
  }
}
