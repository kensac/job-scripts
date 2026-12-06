'use client'

import type { Schema } from '@jobtracker/api-client'
import { api, data } from './request'

/**
 * The person's personal access tokens (the API's /v1/auth/tokens): what a
 * device such as the browser extension authenticates with. The list is a
 * connection, which the page reads through the kit's `useConnection`.
 */

export type AccessToken = Schema<'AccessTokenNode'>
export type AccessTokens = Schema<'AccessTokens'>

/** A new token. `token` is in this answer only; nothing can read it again. */
export type MintedToken = Schema<'MintedToken'>

export function mintToken(name: string): Promise<MintedToken> {
  return data(api.POST('/v1/auth/tokens', { body: { name } }))
}

export function revokeToken(id: number): Promise<{ ok: boolean }> {
  return data(
    api.DELETE('/v1/auth/tokens/{token_id}', {
      params: { path: { token_id: id } },
    }),
  )
}
