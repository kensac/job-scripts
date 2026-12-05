'use client'

import type { JobSource, SourceGroup, SourceRequest } from '../types'
import { call, toArray } from './request'

export function listSources(): Promise<JobSource[]> {
  // Until every source has an admin-written description, fall back to its
  // listings URL so the checkbox list still explains itself. kind and
  // company travel through BY PRESENCE: the endpoint does not serve them
  // yet, and the projection must not be the thing that hides them when it
  // does.
  return call<{ sources: Array<JobSource & { listings_url?: string }> }>(
    'GET',
    '/sources',
  ).then((r) =>
    toArray<JobSource & { listings_url?: string }>(r?.sources).map((s) => ({
      name: s.name,
      description: s.description || s.listings_url || '',
      enabled: Boolean(s.enabled),
      ...(typeof s.kind === 'string' ? { kind: s.kind } : {}),
      ...(typeof s.company === 'string' ? { company: s.company } : {}),
      ...(Array.isArray(s.groups) ? { groups: s.groups } : {}),
      // A held board the catalog switched off arrives as active: false;
      // the page renders it held and leave-only.
      ...(typeof s.active === 'boolean' ? { active: s.active } : {}),
    })),
  )
}

export function putSources(enabled: string[]): Promise<JobSource[]> {
  return call('PUT', '/user/sources', { enabled })
}

/**
 * PATCH /user/sources: the delta write. `added`/`removed` are what
 * actually changed (a name already in its asked-for state is in neither),
 * `enabled` is the authoritative full set afterwards. An unknown or
 * inactive name refuses the WHOLE write (400 UNKNOWN_SOURCE); nothing is
 * half-applied. Exists on the same API change that puts kind/company/
 * groups on the source rows, which is the feature-detect for using it.
 */
export function patchSources(delta: {
  add?: string[]
  remove?: string[]
}): Promise<{ added: string[]; removed: string[]; enabled: string[] }> {
  return call<{
    added?: string[]
    removed?: string[]
    enabled?: string[]
  }>('PATCH', '/user/sources', delta).then((r) => ({
    added: toArray<string>(r?.added),
    removed: toArray<string>(r?.removed),
    enabled: toArray<string>(r?.enabled),
  }))
}

export function createSourceRequest(
  url: string,
  note?: string,
): Promise<SourceRequest> {
  return call('POST', '/user/source-requests', { url, note })
}

export function listSourceRequests(): Promise<SourceRequest[]> {
  return call<{ requests: SourceRequest[] }>(
    'GET',
    '/user/source-requests',
  ).then((r) => toArray<SourceRequest>(r?.requests))
}

export function listSourceGroups(): Promise<SourceGroup[]> {
  return call<{ groups: SourceGroup[] }>('GET', '/source-groups').then((r) =>
    toArray<SourceGroup>(r?.groups),
  )
}

export function applySourceGroup(
  name: string,
  mode: 'replace' | 'add',
): Promise<{ ok: boolean; enabled: string[]; mode: string }> {
  return call('POST', '/user/sources/apply-group', { name, mode })
}
