/** One posting's path to each board and filter (GET .../path). */

export type PathOutcome = 'passed' | 'failed' | 'skipped' | 'pending' | 'info'

export type PathStep = {
  stage: string
  outcome: PathOutcome
  label: string
  detail: string | null
  /** `recorded`: a row says it happened. `evaluated_now`: the rule leaves no
   * row, so it was run again for this posting today. */
  basis: 'recorded' | 'evaluated_now'
  at: string | null
  check: string | null
  prompt_hash: string | null
  filter_id: number | null
}

export type ConsumerPath = {
  kind: 'managed_board' | 'filter' | 'board'
  id: number | null
  name: string
  owner: string | null
  included: boolean | null
  summary: string
  steps: PathStep[]
}

export type PostingPath = {
  job_id: number
  url: string
  title: string | null
  source: string
  steps: PathStep[]
  consumers: ConsumerPath[]
}

export function parsePostingPath(payload: unknown): PostingPath {
  const data = payload as PostingPath
  if (!Array.isArray(data?.steps) || !Array.isArray(data?.consumers))
    throw new Error('Invalid posting path')
  return data
}
