import { adminFetch, pageInfo, toArray } from './client'
import type { Connection } from '../connection'

/**
 * Prices for models no provider datasheet lists
 * (`/v1/admin/model-prices`): a local or OpenAI-compatible model the
 * instance or a person brings, or the embedding model. A model priced by
 * neither a datasheet nor this list is refused before any call to it.
 */
export interface ModelPrice {
  model: string
  /** USD per million tokens. */
  rate_in_per_mtok: number
  rate_out_per_mtok: number
  /** Null bills cache hits at the input rate. */
  rate_cached_in_per_mtok: number | null
  effective_from: string
  note: string
  set_by: number | null
  /** Every price the model has had, this one included. */
  changes: number
  /** A provider datasheet lists the model since: the datasheet bills it. */
  datasheet_priced: boolean
}

/** A connection over the priced models, by name. */
export interface ModelPrices {
  nodes: ModelPrice[]
  page_info: Connection<never>['page_info']
  total_count: number
}

export interface ModelPriceInput {
  rate_in_per_mtok: number
  rate_out_per_mtok: number
  rate_cached_in_per_mtok: number | null
  note: string
}

export async function listModelPrices(p: {
  first: number
  after: string | null
}): Promise<ModelPrices> {
  const q = new URLSearchParams({ first: String(p.first) })
  if (p.after) q.set('after', p.after)
  const r = await adminFetch<{
    nodes?: unknown
    page_info?: unknown
    total_count?: unknown
  }>('GET', `/admin/model-prices?${q}`)
  return {
    nodes: toArray<ModelPrice>(r?.nodes),
    page_info: pageInfo(r?.page_info),
    total_count: typeof r?.total_count === 'number' ? r.total_count : 0,
  }
}

/** Price `model` from now on. The name is kept exactly as sent: a call is
 *  priced by the model name as it is configured. */
export function putModelPrice(
  model: string,
  body: ModelPriceInput,
): Promise<ModelPrice> {
  return adminFetch(
    'PUT',
    `/admin/model-prices/${encodeURIComponent(model)}`,
    body,
  )
}
