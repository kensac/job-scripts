import { adminFetch, pageInfo, toArray } from './client'
import type { Connection } from '../connection'

export interface GroupBudget {
  group_name: string
  /** Weekly token budget; null means unlimited. */
  weekly_token_budget: number | null
  /**
   * Owner-key models this tier may run; null = default policy (unlimited
   * tiers see everything, budgeted tiers the standard set). An empty list
   * means the tier can run nothing on the owner key.
   */
  allowed_models: string[] | null
}

export interface GroupBudgets {
  groups: GroupBudget[]
  /** Every selectable model id, for building the per-tier picker. */
  catalog_models: string[]
}

export async function listGroupBudgets(): Promise<GroupBudgets> {
  const r = await adminFetch<GroupBudgets>('GET', '/admin/group-budgets')
  return {
    groups: toArray<GroupBudget>(r?.groups).map((g) => ({
      ...g,
      allowed_models: Array.isArray(g.allowed_models) ? g.allowed_models : null,
    })),
    catalog_models: toArray(r?.catalog_models),
  }
}

export function putGroupBudget(
  groupName: string,
  weeklyTokenBudget: number | null,
  allowedModels?: string[] | null,
): Promise<void> {
  return adminFetch(
    'PUT',
    `/admin/group-budgets/${encodeURIComponent(groupName)}`,
    { weekly_token_budget: weeklyTokenBudget, allowed_models: allowedModels },
  )
}

export function deleteGroupBudget(groupName: string): Promise<void> {
  return adminFetch(
    'DELETE',
    `/admin/group-budgets/${encodeURIComponent(groupName)}`,
  )
}

export interface AdminUser {
  id: number
  sub: string
  email: string | null
  name: string | null
  groups: string[]
  created_at: string | null
  last_seen_at: string | null
  has_byo_key: boolean
  ai_provider: string | null
  ai_model: string | null
  bypass_sponsorship_filter: boolean
  acted_on: number
  working_set: number
  visible: number
  enabled_filters: number
  sources: number
  owner_tokens_week: number
}

/** The people ledger (job-scripts `GET /admin/users`), a connection. */
export type AdminUsers = Connection<AdminUser> & {
  sortable?: string[]
  /** Multi-column sort echo (job-scripts #483), by presence. */
  sorts?: Array<{ key: string; dir: 'asc' | 'desc' }>
}

/**
 * The people ledger, the `first` people after the cursor `after`. A 404 is
 * surfaced as NOT_FOUND for the page to feature-detect.
 */
export async function listAdminUsers(params: {
  first: number
  after?: string | null
  sort?: string
  dir?: string
  /** Bulk lookup by id (comma list): the shape built for resolving the
   *  handful of user ids a page of rows carries, instead of walking pages. */
  ids?: string
}): Promise<AdminUsers> {
  const q = new URLSearchParams({ first: String(params.first) })
  if (params.after) q.set('after', params.after)
  if (params.sort) q.set('sort', params.sort)
  if (params.dir) q.set('dir', params.dir)
  if (params.ids !== undefined) q.set('ids', params.ids)
  const r = await adminFetch<Partial<AdminUsers>>('GET', `/admin/users?${q}`)
  return {
    nodes: toArray<AdminUser>(r?.nodes),
    page_info: pageInfo(r?.page_info),
    total_count: r?.total_count ?? null,
    ...(Array.isArray(r?.sorts) ? { sorts: r.sorts } : {}),
    // The sortable echo rides through by presence; the page offers
    // sorting only when the API says it honours the params.
    ...(Array.isArray(r?.sortable) ? { sortable: r.sortable } : {}),
  }
}

export interface AdminUserDetail {
  user: {
    id: number
    sub: string
    email: string | null
    name: string | null
    groups: string[]
    created_at: string | null
    last_seen_at: string | null
    ai_provider: string | null
    ai_model: string | null
    ai_params: Record<string, unknown> | null
    bypass_sponsorship_filter: boolean
    criteria: Record<string, unknown> | null
    has_byo_key: boolean
  }
  /** The cap that actually applies to this user (API #151+). null
   *  weekly_token_budget means UNCAPPED, not missing. */
  budget?: {
    owner_key: boolean
    weekly_token_budget: number | null
    spent_this_week: number
    /** The group budget rows that grant this cap, NOT a name. The API
     *  returns the rows from group_budgets, so typing it as a string
     *  rendered "[object Object]", and an empty list is truthy so zero
     *  granting groups rendered a dangling separator with nothing after
     *  it, beside a token budget. */
    granted_by: Array<{
      group_name: string
      weekly_token_budget: number | null
    }> | null
    /** The cap is the instance's default_weekly_token_budget, because no
     *  group of theirs has a budget; granted_by is then empty. Absent from
     *  an API older than the default. */
    by_default?: boolean
  }
  /** Last 30 days, one row per (day, key_source). */
  spend_by_day: Array<{
    day: string
    /** Null when the record did not say whose key paid. */
    key_source: string | null
    tokens: number
    calls: number
  }>
  /** All-time, one row per (purpose, model), largest first. */
  spend_by_purpose: Array<{
    purpose: string | null
    model: string | null
    tokens: number
    calls: number
  }>
  board: Array<{ status: string; count: number; hidden: number }>
  filters: Array<{
    id: number
    name: string
    enabled: boolean
    on_ambiguous: string | null
    fail_closed: boolean
    updated_at: string | null
  }>
  sources: string[]
  uploads: { total: number; failed: number } | null
  reports: { open: number; total: number } | null
  recent_tasks: Array<{
    id: number | string
    kind: string
    status: string
    worker: string | null
    created_at: string | null
    finished_at: string | null
  }>
}

/** The groups stored for a person after an edit. `overwritten_by` names
 *  what will replace them: `proxy` (the trusted proxy's groups header at
 *  their next request) or a sign-in provider's id (its groups claim at
 *  their next sign-in). Empty: the edit stands. */
export interface StoredGroups {
  groups: string[]
  overwritten_by: string[]
}

/** Set the groups stored for a person, which decide administration,
 *  budgets and board access. The API refuses 409 LAST_ADMIN rather than
 *  leave the instance with no administrator. */
export function putUserGroups(
  id: number,
  groups: string[],
): Promise<StoredGroups> {
  return adminFetch<StoredGroups>('PUT', `/admin/users/${id}/groups`, {
    groups,
  })
}

/** Full drill-down for one user: settings, spend, board, activity. */
export async function getAdminUserDetail(id: number): Promise<AdminUserDetail> {
  return adminFetch<AdminUserDetail>('GET', `/admin/users/${id}`)
}

export interface AdminInvite {
  pk: string
  email: string
  expires: string | null
  single_use: boolean
}

/**
 * Invitations by email, built in or through the instance's identity provider
 * when one is configured. While neither can make a link, list answers
 * configured:false and create refuses 503 INVITES_NOT_CONFIGURED.
 */
export async function listInvites(): Promise<{
  rows: AdminInvite[]
  configured: boolean
}> {
  const r = await adminFetch<{ rows?: AdminInvite[]; configured?: boolean }>(
    'GET',
    '/admin/invites',
  )
  return { rows: toArray(r?.rows), configured: Boolean(r?.configured) }
}

export async function createInvite(email: string): Promise<{
  ok: boolean
  invite_url: string
  expires: string
  emailed: boolean
  pk: string
}> {
  return adminFetch('POST', '/admin/invites', { email })
}

export async function revokeInvite(pk: string): Promise<{ ok: boolean }> {
  return adminFetch('DELETE', `/admin/invites/${encodeURIComponent(pk)}`)
}
