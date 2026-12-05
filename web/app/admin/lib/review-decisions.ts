export interface GateReport {
  generated_at: string
  window_start: string
  window_end: string
  days: number
  population: string
  coverage: string
  first_recorded_at: string | null
  rows: {
    stage: string
    mode: string
    action: string
    decisions: number
    distinct_jobs: number
    recorded_outcomes: number
    unpriced_outcomes: number
    without_recorded_outcome: number
    known_cost_usd: number
    actual_cost_usd: number | null
    agreed_reject: number
    false_reject: number
    unresolved: number
  }[]
  filters: Record<string, string[]>
  filterable: string[]
  avoided_cost: {
    estimated_avoided_cost_usd: number | null
    estimated_decisions: number
    unestimated_decisions: number
    reference_outcomes: number
    basis: string
  }
  actual_cost_basis: string
}
