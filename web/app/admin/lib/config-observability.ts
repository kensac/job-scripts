export interface FilterScopeOption {
  kind: 'managed_board' | 'personal_filter'
  id: number
  name: string
  user_id: number
  prompt_hash: string
  active: boolean
  revision: number | null
}

export interface FilterScopeOptions {
  scopes: FilterScopeOption[]
  filters: Record<string, string[]>
  filterable: string[]
}

export interface ConfigHistoryPage {
  items: {
    id: number
    key: string
    old_value: unknown
    new_value: unknown
    old_value_present: boolean
    actor_user_id: number
    created_at: string
  }[]
  next_before_id: number | null
}

export function parseFilterScopeOptions(payload: unknown): FilterScopeOptions {
  const data = payload as FilterScopeOptions
  if (!Array.isArray(data?.scopes))
    throw new Error('Invalid filter scopes response')
  return data
}
