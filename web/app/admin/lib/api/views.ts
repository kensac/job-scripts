import { adminFetch, toArray } from './client'

// ---- Saved views (per admin user, the tracker's /user/views rows) ------

export interface AdminViewRow {
  id: string | number
  page: string
  name: string
  state: unknown
  is_default: boolean
  position?: number
}
export function listAdminViews(page: string): Promise<AdminViewRow[]> {
  return adminFetch<{ views?: unknown }>(
    'GET',
    `/user/views?page=${encodeURIComponent(page)}`,
  ).then((r) => toArray<AdminViewRow>(r?.views))
}
export function createAdminView(body: {
  page: string
  name: string
  state: unknown
  is_default?: boolean
}): Promise<AdminViewRow> {
  return adminFetch('POST', '/user/views', body)
}
export function updateAdminView(
  id: string,
  patch: Record<string, unknown>,
): Promise<unknown> {
  return adminFetch('PATCH', `/user/views/${encodeURIComponent(id)}`, patch)
}
export function deleteAdminView(id: string): Promise<unknown> {
  return adminFetch('DELETE', `/user/views/${encodeURIComponent(id)}`)
}
