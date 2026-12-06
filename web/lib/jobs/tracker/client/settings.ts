'use client'

import type { ViewRow } from '@/lib/saved-views'
import {
  TrackerApiError,
  type BootstrapResponse,
  type GmailStatus,
  type ModelCatalog,
  type SettingsPut,
  type TrackerSettings,
  type UsageInfo,
} from '../types'
import { api, coalesce, data } from './request'

export function bootstrap(): Promise<BootstrapResponse> {
  return data(api.POST('/v1/users/bootstrap'))
}

const inflightSettings = { p: null as Promise<TrackerSettings> | null }

/** providers legitimately has at most one entry (the user's own provider,
 *  or openai for owner-grant users) and can be empty for no-key accounts. */
export function getModels(): Promise<ModelCatalog> {
  return data(api.GET('/v1/models'))
}

export function deleteApiKey(): Promise<{ ok: boolean }> {
  return data(api.DELETE('/v1/user/settings/api-key'))
}

export function getSettings(): Promise<TrackerSettings> {
  return coalesce(inflightSettings, () => data(api.GET('/v1/user/settings')))
}

/**
 * Saved views on the account (GET/POST/PATCH/DELETE /user/views), by
 * presence: a 404 from an older deploy is the signal the store reads to
 * fall back to prefs. `state` is opaque JSON to the API (under 32 KB);
 * the canonical shape is lib/saved-views' ViewState.
 */
export function listViews(page?: string): Promise<ViewRow[]> {
  return data(api.GET('/v1/user/views', { params: { query: { page } } })).then(
    (r) => r.views,
  )
}
export function createView(
  page: string,
  body: { name: string; state: unknown; is_default?: boolean },
): Promise<ViewRow> {
  return data(
    api.POST('/v1/user/views', {
      body: {
        page,
        name: body.name,
        state: body.state as Record<string, unknown>,
        is_default: body.is_default ?? false,
      },
    }),
  )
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
  return data(
    api.PATCH('/v1/user/views/{view_id}', {
      params: { path: { view_id: Number(id) } },
      body: { ...patch, state: patch.state as Record<string, unknown> },
    }),
  )
}
export function deleteView(id: string): Promise<unknown> {
  return data(
    api.DELETE('/v1/user/views/{view_id}', {
      params: { path: { view_id: Number(id) } },
    }),
  )
}

export function putSettings(patch: SettingsPut): Promise<TrackerSettings> {
  return data(api.PUT('/v1/user/settings', { body: patch }))
}

export function putApiKey(
  apiKey: string,
  provider: string,
  baseUrl?: string,
): Promise<{ ok: boolean }> {
  return data(
    api.PUT('/v1/user/settings/api-key', {
      body: { api_key: apiKey, provider, base_url: baseUrl },
    }),
  )
}

export function getUsage(): Promise<UsageInfo> {
  return data(api.GET('/v1/user/usage'))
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
  return data(api.GET('/v1/user/gmail/status')).catch(
    (e: unknown): GmailStatus => {
      const missing =
        e instanceof TrackerApiError && (e.status === 404 || e.status === 405)
      return missing
        ? GMAIL_UNAVAILABLE
        : { ...GMAIL_UNAVAILABLE, read_failed: true }
    },
  )
}

/**
 * Starts the OAuth flow. Sends no redirect URI: the instance has one
 * callback, under its JOBTRACKER_PUBLIC_URL, and the server sends consent
 * back there (api.oauth.provider.redirect_uris).
 */
export function authorizeGmail(): Promise<{ authorization_url: string }> {
  return data(api.POST('/v1/user/gmail/authorize', { body: {} }))
}

/** code and state go through UNCHANGED: state is an authenticated token. */
export function gmailCallback(
  code: string,
  state: string,
): Promise<GmailStatus> {
  return data(api.POST('/v1/user/gmail/callback', { body: { code, state } }))
}

export function disconnectGmail(): Promise<{ ok: boolean }> {
  return data(api.DELETE('/v1/user/gmail'))
}
