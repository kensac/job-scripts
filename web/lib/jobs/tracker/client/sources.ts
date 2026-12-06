'use client'

import type { Schema } from '@jobtracker/api-client'
import type { JobSource, SourceGroup, SourceRequest } from '../types'
import { api, data } from './request'

export function listSources(): Promise<JobSource[]> {
  // Until every source has an admin-written description, fall back to its
  // listings URL so the checkbox list still explains itself.
  return data(api.GET('/v1/sources')).then((r) =>
    r.sources.map((s) => ({
      ...s,
      description: s.description || s.listings_url,
    })),
  )
}

export function putSources(enabled: string[]): Promise<{ ok: boolean }> {
  return data(api.PUT('/v1/user/sources', { body: { enabled } }))
}

/**
 * PATCH /user/sources: the delta write. `added`/`removed` are what
 * actually changed (a name already in its asked-for state is in neither),
 * `enabled` is the authoritative full set afterwards. An unknown or
 * inactive name refuses the WHOLE write (400 UNKNOWN_SOURCE); nothing is
 * half-applied.
 */
export function patchSources(delta: {
  add?: string[]
  remove?: string[]
}): Promise<Schema<'SourcesPatched'>> {
  return data(api.PATCH('/v1/user/sources', { body: delta }))
}

export function createSourceRequest(
  url: string,
  note?: string,
): Promise<Schema<'NewSourceRequest'>> {
  return data(
    api.POST('/v1/user/source-requests', { body: { url, note: note ?? '' } }),
  )
}

export function listSourceRequests(): Promise<SourceRequest[]> {
  return data(api.GET('/v1/user/source-requests')).then((r) => r.requests)
}

export function listSourceGroups(): Promise<SourceGroup[]> {
  return data(api.GET('/v1/source-groups')).then((r) => r.groups)
}

export function applySourceGroup(
  name: string,
  mode: 'replace' | 'add',
): Promise<Schema<'GroupApplied'>> {
  return data(
    api.POST('/v1/user/sources/apply-group', { body: { name, mode } }),
  )
}
