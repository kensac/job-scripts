import type { Schema } from '@jobtracker/api-client'
import { adminApi, data } from './client'

/**
 * A tier's budget: `weekly_token_budget` null means unlimited;
 * `allowed_models` are the owner-key models this tier may run, null for
 * the default policy (unlimited tiers see everything, budgeted tiers the
 * standard set), and an empty list means it can run nothing on the owner
 * key.
 */
export type GroupBudget = Schema<'GroupBudget'>

/** The tiers, and every selectable model id for the per-tier picker. */
export type GroupBudgets = Schema<'GroupBudgets'>

export function listGroupBudgets(): Promise<GroupBudgets> {
  return data(adminApi().GET('/v1/admin/group-budgets'))
}

export async function putGroupBudget(
  groupName: string,
  weeklyTokenBudget: number | null,
  allowedModels?: string[] | null,
): Promise<void> {
  await data(
    adminApi().PUT('/v1/admin/group-budgets/{group_name}', {
      params: { path: { group_name: groupName } },
      body: {
        weekly_token_budget: weeklyTokenBudget,
        allowed_models: allowedModels,
      },
    }),
  )
}

export async function deleteGroupBudget(groupName: string): Promise<void> {
  await data(
    adminApi().DELETE('/v1/admin/group-budgets/{group_name}', {
      params: { path: { group_name: groupName } },
    }),
  )
}

export type AdminUser = Schema<'UserLedgerRow'>

/** The people ledger (job-scripts `GET /admin/users`), a connection, with
 *  the sort it applied and the keys it can sort by. */
export type AdminUsers = Schema<'UserLedger'>

/** The people ledger, the `first` people after the cursor `after`. */
export function listAdminUsers(params: {
  first: number
  after?: string | null
  sort?: string
  dir?: string
  /** Bulk lookup by id (comma list): the shape built for resolving the
   *  handful of user ids a page of rows carries, instead of walking pages. */
  ids?: string
}): Promise<AdminUsers> {
  return data(
    adminApi().GET('/v1/admin/users', {
      params: {
        query: {
          first: params.first,
          after: params.after || undefined,
          sort: params.sort || undefined,
          dir: params.dir || undefined,
          ids: params.ids,
        },
      },
    }),
  )
}

/**
 * Full drill-down for one user: settings, spend, board, activity.
 * `budget.weekly_token_budget` null means UNCAPPED, not missing;
 * `budget.granted_by` are the group budget rows that grant the cap, not a
 * name. `spend_by_day` is the last 30 days, one row per (day, key_source);
 * `spend_by_purpose` is all-time, one row per (purpose, model).
 */
export type AdminUserDetail = Schema<'UserDetail'>

export function getAdminUserDetail(id: number): Promise<AdminUserDetail> {
  return data(
    adminApi().GET('/v1/admin/users/{user_id}', {
      params: { path: { user_id: id } },
    }),
  )
}

/** The groups stored for a person after an edit. `overwritten_by` names
 *  what will replace them, which happens only while the instance's
 *  `groups_follow_identity_provider` setting is on: `proxy` (the trusted
 *  proxy's groups header at their next request) or a sign-in provider's id
 *  (its groups claim at their next sign-in). Empty: the edit stands. */
export type StoredGroups = Schema<'StoredGroups'>

/** Set the groups stored for a person, which decide administration,
 *  budgets and board access. The API refuses 409 LAST_ADMIN rather than
 *  leave the instance with no administrator. */
export function putUserGroups(
  id: number,
  groups: string[],
): Promise<StoredGroups> {
  return data(
    adminApi().PUT('/v1/admin/users/{user_id}/groups', {
      params: { path: { user_id: id } },
      body: { groups },
    }),
  )
}

/** What asking for a person's deletion touched. `already`: an earlier
 *  request had asked, and nothing changed. */
export type DeletedUser = Schema<'DeletedUser'>

/** Delete a person and everything that is theirs. Their account stops
 *  working at once and a worker removes their rows. The API refuses 409
 *  LAST_ADMIN and DELETE_OWN_ACCOUNT. */
export function deleteUser(id: number): Promise<DeletedUser> {
  return data(
    adminApi().DELETE('/v1/admin/users/{user_id}', {
      params: { path: { user_id: id } },
    }),
  )
}

export type AdminInvite = Schema<'Invite'>

/**
 * Invitations by email, built in or through the instance's identity provider
 * when one is configured. While neither can make a link, list answers
 * configured:false and create refuses 503 INVITES_NOT_CONFIGURED.
 */
export function listInvites(): Promise<Schema<'InviteList'>> {
  return data(adminApi().GET('/v1/admin/invites'))
}

export function createInvite(email: string): Promise<Schema<'InviteCreated'>> {
  return data(adminApi().POST('/v1/admin/invites', { body: { email } }))
}

export function revokeInvite(pk: string): Promise<{ ok: boolean }> {
  return data(
    adminApi().DELETE('/v1/admin/invites/{pk}', {
      params: { path: { pk } },
    }),
  )
}
