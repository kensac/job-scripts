import type { Schema } from '@jobtracker/api-client'
import { adminApi, data } from './client'

// ---- Saved views (per admin user, the tracker's /user/views rows) ------

export type AdminViewRow = Schema<'View'>

export function listAdminViews(page: string): Promise<AdminViewRow[]> {
  return data(
    adminApi().GET('/v1/user/views', { params: { query: { page } } }),
  ).then((r) => r.views)
}
export function createAdminView(body: {
  page: string
  name: string
  state: unknown
  is_default?: boolean
}): Promise<AdminViewRow> {
  return data(
    adminApi().POST('/v1/user/views', {
      body: {
        page: body.page,
        name: body.name,
        state: body.state as Record<string, unknown>,
        is_default: body.is_default ?? false,
      },
    }),
  )
}
export function updateAdminView(
  id: string,
  patch: Partial<{
    name: string
    state: unknown
    is_default: boolean
    position: number
  }>,
): Promise<AdminViewRow> {
  return data(
    adminApi().PATCH('/v1/user/views/{view_id}', {
      params: { path: { view_id: Number(id) } },
      body: { ...patch, state: patch.state as Record<string, unknown> },
    }),
  )
}
export function deleteAdminView(id: string): Promise<Schema<'ViewDeleted'>> {
  return data(
    adminApi().DELETE('/v1/user/views/{view_id}', {
      params: { path: { view_id: Number(id) } },
    }),
  )
}
