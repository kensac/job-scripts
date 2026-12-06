'use client'

import { call } from './request'

/**
 * The person's personal access tokens (the API's /v1/auth/tokens): what a
 * device such as the browser extension authenticates with. The list is a
 * connection, which the page reads through the kit's `useConnection`.
 */

export interface AccessToken {
  id: number
  name: string
  created_at: string
  last_used_at: string | null
}

export interface AccessTokens {
  nodes: AccessToken[]
  page_info: { end_cursor: string | null; has_next_page: boolean }
  total_count: number
}

/** A new token. `token` is in this answer only; nothing can read it again. */
export interface MintedToken {
  id: number
  name: string
  token: string
  created_at: string
}

export function mintToken(name: string): Promise<MintedToken> {
  return call('POST', '/auth/tokens', { name })
}

export function revokeToken(id: number): Promise<{ ok: boolean }> {
  return call('DELETE', `/auth/tokens/${id}`)
}
