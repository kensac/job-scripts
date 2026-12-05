'use client'

import type { ViewRow } from '@/lib/saved-views'
import {
  TrackerApiError,
  type AiProvider,
  type BootstrapResponse,
  type GmailStatus,
  type ModelCatalog,
  type TrackerSettings,
  type UsageInfo,
} from '../types'
import { call, coalesce, toArray } from './request'

export function bootstrap(): Promise<BootstrapResponse> {
  return call('POST', '/users/bootstrap')
}

const inflightSettings = { p: null as Promise<TrackerSettings> | null }

export function getModels(): Promise<ModelCatalog> {
  // providers legitimately has at most one entry (the user's own provider,
  // or openai for owner-grant users) and can be empty for no-key accounts.
  return call<ModelCatalog>('GET', '/models').then((c) => ({
    providers: toArray<ModelCatalog['providers'][number]>(c?.providers).map(
      (p) => ({ ...p, models: toArray(p?.models), params: toArray(p?.params) }),
    ),
    owner_key_models: toArray<string>(c?.owner_key_models),
    addable_providers: toArray<AiProvider>(c?.addable_providers),
  }))
}

export function deleteApiKey(): Promise<{ ok: boolean }> {
  return call('DELETE', '/user/settings/api-key')
}

export function getSettings(): Promise<TrackerSettings> {
  return coalesce(inflightSettings, () => call('GET', '/user/settings'))
}

/**
 * Saved views on the account (GET/POST/PATCH/DELETE /user/views), by
 * presence: a 404 from an older deploy is the signal the store reads to
 * fall back to prefs. `state` is opaque JSON to the API (under 32 KB);
 * the canonical shape is lib/saved-views' ViewState.
 */
export function listViews(page?: string): Promise<ViewRow[]> {
  return call<{ views?: unknown }>(
    'GET',
    page === undefined
      ? '/user/views'
      : `/user/views?page=${encodeURIComponent(page)}`,
  ).then((r) => toArray<ViewRow>(r?.views))
}
export function createView(
  page: string,
  body: { name: string; state: unknown; is_default?: boolean },
): Promise<ViewRow> {
  return call('POST', '/user/views', { page, ...body })
}
export function updateView(
  id: string,
  patch: Partial<{
    name: string
    state: unknown
    is_default: boolean
    position: number
  }>,
): Promise<unknown> {
  return call('PATCH', `/user/views/${encodeURIComponent(id)}`, patch)
}
export function deleteView(id: string): Promise<unknown> {
  return call('DELETE', `/user/views/${encodeURIComponent(id)}`)
}

export function putSettings(
  patch: Partial<TrackerSettings>,
): Promise<TrackerSettings> {
  return call('PUT', '/user/settings', patch)
}

export function putApiKey(
  apiKey: string,
  provider: AiProvider,
  baseUrl?: string,
): Promise<{ saved: boolean }> {
  return call('PUT', '/user/settings/api-key', {
    api_key: apiKey,
    provider,
    base_url: baseUrl,
  })
}

export function getUsage(): Promise<UsageInfo> {
  return call<UsageInfo>('GET', '/user/usage').then((u) => ({
    owner_key: Boolean(u?.owner_key),
    has_byo_key: Boolean(u?.has_byo_key),
    weekly_token_budget: u?.weekly_token_budget ?? null,
    spent_this_week: u?.spent_this_week ?? 0,
    key_source: u?.key_source ?? null,
    owner_key_models: toArray<string>(u?.owner_key_models),
    spend_by_day: toArray(u?.spend_by_day),
    spend_by_purpose: toArray(u?.spend_by_purpose),
    // By presence: the Limits panel renders only where the API says them.
    ...(u?.limits &&
    typeof u.limits === 'object' &&
    typeof u.limits.enabled_filters === 'number' &&
    (u.limits.max_age_days === null ||
      typeof u.limits.max_age_days === 'number')
      ? {
          limits: {
            enabled_filters: u.limits.enabled_filters,
            max_age_days: u.limits.max_age_days,
          },
        }
      : {}),
  }))
}

const GMAIL_UNAVAILABLE: GmailStatus = {
  available: false,
  connected: false,
  provider: null,
  account_email: null,
  scopes: [],
  needs_reconnect: false,
  invalid_reason: null,
  connected_at: null,
}

/**
 * An endpoint that is not there (an older API) genuinely means "not
 * available" and degrades. Any other failure means we did not learn the
 * answer, which is a different thing: it comes back flagged so the panel
 * can say so instead of disappearing as though the account had no Gmail.
 */
export function getGmailStatus(): Promise<GmailStatus> {
  return call<Partial<GmailStatus>>('GET', '/user/gmail/status')
    .then((r) => ({
      ...GMAIL_UNAVAILABLE,
      ...r,
      scopes: toArray<string>(r?.scopes),
      available: Boolean(r?.available),
      connected: Boolean(r?.connected),
      needs_reconnect: Boolean(r?.needs_reconnect),
    }))
    .catch((e: unknown) => {
      const missing =
        e instanceof TrackerApiError && (e.status === 404 || e.status === 405)
      return missing
        ? GMAIL_UNAVAILABLE
        : { ...GMAIL_UNAVAILABLE, read_failed: true }
    })
}

/**
 * Starts the OAuth flow. The redirect URI is a binary choice between the
 * two registered values (production default vs localhost dev), never built
 * from window.location: the server holds an allowlist and refuses anything
 * else.
 */
export function authorizeGmail(
  redirectUri?: string,
): Promise<{ authorization_url: string }> {
  return call(
    'POST',
    '/user/gmail/authorize',
    redirectUri ? { redirect_uri: redirectUri } : {},
  )
}

/** code and state go through UNCHANGED: state is an authenticated token. */
export function gmailCallback(
  code: string,
  state: string,
): Promise<GmailStatus> {
  return call('POST', '/user/gmail/callback', { code, state })
}

export function disconnectGmail(): Promise<{ ok: boolean }> {
  return call('DELETE', '/user/gmail')
}
