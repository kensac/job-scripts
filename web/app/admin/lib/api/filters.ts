import type { Schema } from '@jobtracker/api-client'
import {
  adminApi,
  adminFetch,
  data,
  filterableEcho,
  num,
  optNum,
  toArray,
} from './client'

export type AdminFilterPreset = Schema<'FilterPreset'>
type PresetFields = Omit<AdminFilterPreset, 'id' | 'created_at' | 'updated_at'>

export function listFilterPresetsAdmin(): Promise<AdminFilterPreset[]> {
  return data(adminApi().GET('/v1/admin/filter-presets')).then((r) => r.presets)
}

export function createFilterPreset(
  preset: PresetFields,
): Promise<AdminFilterPreset> {
  return data(adminApi().POST('/v1/admin/filter-presets', { body: preset }))
}

export function updateFilterPreset(
  id: string | number,
  patch: Partial<PresetFields>,
): Promise<AdminFilterPreset> {
  return data(
    adminApi().PATCH('/v1/admin/filter-presets/{preset_id}', {
      params: { path: { preset_id: Number(id) } },
      body: patch,
    }),
  )
}

export async function deleteFilterPreset(id: string | number): Promise<void> {
  await data(
    adminApi().DELETE('/v1/admin/filter-presets/{preset_id}', {
      params: { path: { preset_id: Number(id) } },
    }),
  )
}

/* ------------------------------------------------- filter insight */

/**
 * Why the AI filters reject, aggregated over the reason text of every
 * rejection in the window.
 *
 * A row is a PROMPT VERSION, not a filter. `ai_queries` carries no
 * filter_id: the only link to a filter is `prompt_hash` plus a free-text
 * name, and neither is a stable identity (one name has spanned several
 * prompts as it was edited, and one prompt has carried several names as the
 * naming convention changed mid-corpus). Keying a row on the hash makes a
 * row that straddles a prompt edit structurally impossible, rather than
 * merely flagged; `sibling_hashes_by_name` is how the name-level question
 * stays answerable.
 *
 * Reason labels OVERLAP. One rationale usually cites several things at once
 * ("16 years experience, not appropriate for a new grad, plus no pay
 * information" is both a seniority and a missing-pay rejection), measured at
 * 1.53 labels per rejection corpus-wide. Group counts therefore do not sum
 * to the rejection total, and any part-of-whole form (pie, stacked-100%, a
 * bare "X% of rejections") is a lie built from true counts. Rank by count
 * and render the denominator beside it.
 */
export interface ReasonBucket {
  decisions: number
  distinct_jobs: number
  /** Distinct phrasings collapsed into this bucket. The reasons are model
   *  prose, so this is never 1: the count keeps the UI from implying one
   *  string was emitted `decisions` times. */
  distinct_phrasings: number
  /** Verbatim model output. Fewer than requested when the bucket has fewer
   *  distinct phrasings than the `examples` param asked for. */
  examples: string[]
  /** Rationales deciding on data the posting never supplied, rather than on
   *  data that fell short. Null when the API predates the field: absent, not
   *  zero, because zero is a measurement and this would not be one. */
  evidence_missing_decisions: number | null
  evidence_missing_distinct_jobs: number | null
}

/** A taxonomy bucket. `key` is a stable server-side constant, safe in a URL
 *  and stable across deploys; the residual bucket has no key. */
export interface ReasonGroup extends ReasonBucket {
  key: string
  label: string
}

/**
 * Which current filter, if any, this prompt text belongs to. `user_filters`
 * stores only a filter's CURRENT hash, so editing a prompt orphans its old
 * hash while the append-only log keeps its verdicts: roughly half the corpus
 * cannot be attributed to one person. The state is explicit rather than a
 * nullable email, because a nullable email reads as an answer.
 *
 * - `resolved`: exactly one current filter has this prompt text.
 * - `shared`: several users independently hold identical filter text.
 * - `unknown`: no current filter has this text. It was edited or deleted,
 *   and nothing in the schema distinguishes those.
 */
export interface PromptOwner {
  state: 'resolved' | 'shared' | 'unknown'
  user_count: number
  users: Array<{ sub: string; email: string }>
}

export interface PromptVersionInsight {
  prompt_hash: string
  /** Every name observed for this hash in the window, usually one. Empty
   *  when the log outlived the filter; the hash is then the identity. */
  filter_names: string[]
  /** Per name observed for this hash, how many OTHER prompt versions carry
   *  that same name in the window. A map rather than a count because one
   *  prompt can carry several names at once, and "how many siblings" then
   *  has a different answer per name. Above zero means the name was edited
   *  and its versions must not be read as one filter. */
  sibling_hashes_by_name: Record<string, number>
  first_seen: string | null
  last_seen: string | null
  owner: PromptOwner
  /** False when the row has too few decisions to read a breakdown from.
   *  Such a row renders its counts and nothing else: no chart. */
  sufficient: boolean
  totals: {
    evaluated: number
    passed: number
    rejected: number
    /** Rejections that actually RECORDED a reason, which is the population
     *  the groups are computed over and therefore the only correct
     *  denominator for a group share. It is smaller than `rejected`: the
     *  batched paths recorded no reason at all between 2026-08-27 and the
     *  fix that restored them, so historical rows are permanently without
     *  one. Dividing by `rejected` understates every share by the size of
     *  that gap. Null when the API predates the field. */
    rejected_with_reason: number | null
    /** Decisions exceed jobs: re-evaluation appends rather than replaces
     *  (2.2 decisions per job corpus-wide), so the two are never derived
     *  from one another and every rendered count says which it is. */
    distinct_jobs_evaluated: number
    distinct_jobs_rejected: number
    /** NOT the sum of the groups' evidence_missing counts: a reason in
     *  three groups is still one decision, so the per-group counts overcount
     *  it exactly as the group counts themselves do. This is the figure for
     *  any headline; the per-group ones are only valid inside their row. */
    evidence_missing_decisions: number | null
    evidence_missing_distinct_jobs: number | null
  }
  /** Sorted by `decisions` desc. Denominated in `totals.rejected`: only a
   *  rejection carries a reason to classify. */
  groups: ReasonGroup[]
  /** Reasons matching none of the taxonomy keys. A genuine residual with no
   *  overlap, always present so it stays visible instead of hidden. */
  ungrouped: ReasonBucket
}

/** How `evidence_missing_*` was decided. Shipped so the UI can describe the
 *  method instead of asserting a classification: it is a phrase match over
 *  model prose, and it should read as the heuristic it is. */
export interface EvidenceMissingCriterion {
  method: string
  description: string
  phrases: string[]
}

/**
 * How the `examples` on each group were chosen. Shipped by the API so the
 * caption can be rendered from the payload rather than recalled: the
 * selection is a reproducible SAMPLE, and describing it as the most common
 * would assert a typicality it does not have, because phrasings in this
 * corpus almost never repeat.
 */
export interface ExamplesSelection {
  method: string
  ordered_by: string
  /** Written for a human reader; render as prose. */
  description: string
}

export interface FilterInsights {
  /** The params this endpoint accepts as filters (job-scripts #362). */
  filterable?: string[]
  window_days: number
  /** What the counts count, for labelling. */
  unit: string
  /** The API stating what the shape already implies: group counts overlap,
   *  so they do not sum to the rejection total and no part-of-whole form is
   *  honest over them. */
  overlapping_groups: boolean
  /** The sufficiency threshold actually applied, echoed by the API so the
   *  UI draws the same line the server did. */
  min_decisions: number
  evidence_missing_criterion: EvidenceMissingCriterion | null
  examples_selection: ExamplesSelection | null
  prompt_versions: PromptVersionInsight[]
}

function toBucket(v: unknown): ReasonBucket {
  const b = (v ?? {}) as Record<string, unknown>
  return {
    decisions: num(b.decisions),
    distinct_jobs: num(b.distinct_jobs),
    distinct_phrasings: num(b.distinct_phrasings),
    examples: toArray<string>(b.examples).filter((s) => typeof s === 'string'),
    evidence_missing_decisions: optNum(b.evidence_missing_decisions),
    evidence_missing_distinct_jobs: optNum(b.evidence_missing_distinct_jobs),
  }
}

/** A string->count map, keeping only real numbers so a malformed entry
 *  cannot render as a sibling count of NaN. */
function toCountMap(v: unknown): Record<string, number> {
  const out: Record<string, number> = {}
  if (v && typeof v === 'object' && !Array.isArray(v)) {
    for (const [k, n] of Object.entries(v as Record<string, unknown>)) {
      if (typeof n === 'number' && Number.isFinite(n)) out[k] = n
    }
  }
  return out
}

function toOwner(v: unknown): PromptOwner {
  const o = (v ?? {}) as Record<string, unknown>
  const state =
    o.state === 'resolved' || o.state === 'shared' ? o.state : 'unknown'
  const users = toArray<{ sub?: string; email?: string }>(o.users).map((u) => ({
    sub: typeof u?.sub === 'string' ? u.sub : '',
    email: typeof u?.email === 'string' ? u.email : '',
  }))
  return { state, user_count: num(o.user_count), users }
}

/** The rejection-reason groups with their labels (GET /admin/filter-insights/groups). */
export async function getReasonGroups(): Promise<
  Array<{ key: string; label: string }>
> {
  const r = await adminFetch<{ groups?: unknown }>(
    'GET',
    '/admin/filter-insights/groups',
  )
  return toArray<{ key?: unknown; label?: unknown }>(r?.groups).filter(
    (g): g is { key: string; label: string } =>
      typeof g.key === 'string' && typeof g.label === 'string',
  )
}

/**
 * The audit's rejection-reason breakdown, one row per prompt version.
 */
export async function getFilterInsights(
  days = 30,
  opts: { minDecisions?: number; examples?: number; user?: string } = {},
): Promise<FilterInsights> {
  const q = new URLSearchParams({ days: String(days) })
  if (opts.minDecisions !== undefined)
    q.set('min_decisions', String(opts.minDecisions))
  if (opts.examples !== undefined) q.set('examples', String(opts.examples))
  if (opts.user) q.set('user', opts.user)
  const r = await adminFetch<Record<string, unknown>>(
    'GET',
    `/admin/filter-insights/rejection-reasons?${q}`,
  )
  const sel = r?.examples_selection as Record<string, unknown> | undefined
  const crit = r?.evidence_missing_criterion as
    Record<string, unknown> | undefined
  return {
    window_days: num(r?.window_days) || days,
    unit: typeof r?.unit === 'string' ? r.unit : 'decisions',
    overlapping_groups: r?.overlapping_groups !== false,
    min_decisions: num(r?.min_decisions),
    ...filterableEcho(r?.filterable),
    evidence_missing_criterion: crit
      ? {
          method: typeof crit.method === 'string' ? crit.method : '',
          description:
            typeof crit.description === 'string' ? crit.description : '',
          phrases: toArray<string>(crit.phrases),
        }
      : null,
    examples_selection:
      sel &&
      typeof sel.method === 'string' &&
      typeof sel.ordered_by === 'string'
        ? {
            method: sel.method,
            ordered_by: sel.ordered_by,
            description:
              typeof sel.description === 'string' ? sel.description : '',
          }
        : null,
    prompt_versions: toArray<Record<string, unknown>>(r?.prompt_versions).map(
      (f) => {
        const t = (f.totals ?? {}) as Record<string, unknown>
        return {
          prompt_hash: typeof f.prompt_hash === 'string' ? f.prompt_hash : '',
          filter_names: toArray<string>(f.filter_names).filter(
            (s) => typeof s === 'string' && s.length > 0,
          ),
          sibling_hashes_by_name: toCountMap(f.sibling_hashes_by_name),
          first_seen: typeof f.first_seen === 'string' ? f.first_seen : null,
          last_seen: typeof f.last_seen === 'string' ? f.last_seen : null,
          owner: toOwner(f.owner),
          sufficient: f.sufficient !== false,
          totals: {
            evaluated: num(t.evaluated),
            passed: num(t.passed),
            rejected: num(t.rejected),
            rejected_with_reason: optNum(t.rejected_with_reason),
            distinct_jobs_evaluated: num(t.distinct_jobs_evaluated),
            distinct_jobs_rejected: num(t.distinct_jobs_rejected),
            evidence_missing_decisions: optNum(t.evidence_missing_decisions),
            evidence_missing_distinct_jobs: optNum(
              t.evidence_missing_distinct_jobs,
            ),
          },
          groups: toArray<Record<string, unknown>>(f.groups).map((g) => ({
            ...toBucket(g),
            key: typeof g.key === 'string' ? g.key : '',
            label: typeof g.label === 'string' ? g.label : '',
          })),
          ungrouped: toBucket(f.ungrouped),
        }
      },
    ),
  }
}

/**
 * Every distinct phrasing in one group of one prompt version, with counts.
 *
 * The counts are the point. A group of 159 phrasings could be three
 * sentences repeated fifty times or 159 near-unique ones, and those mean
 * different things about whether the grouping is doing real work. Measured
 * corpus-wide it is emphatically the latter: only 30 of 14,050 distinct
 * phrasings repeat at all.
 *
 * Paged because one group of one prompt version reaches 2,392 distinct
 * phrasings in production, which is not a list to render at once.
 */
export interface GroupPhrasings {
  total_phrasings: number
  total_decisions: number
  returned: number
  offset: number
  limit: number
  has_more: boolean
  phrasings: Array<{
    phrasing: string
    decisions: number
    distinct_jobs: number
  }>
}

export async function getGroupPhrasings(p: {
  promptHash: string
  /** Omit for the whole prompt version; 'ungrouped' for the residual. */
  group?: string
  days?: number
  limit?: number
  offset?: number
}): Promise<GroupPhrasings> {
  const q = new URLSearchParams({ prompt_hash: p.promptHash })
  if (p.group) q.set('group', p.group)
  if (p.days !== undefined) q.set('days', String(p.days))
  if (p.limit !== undefined) q.set('limit', String(p.limit))
  if (p.offset !== undefined) q.set('offset', String(p.offset))
  const r = await adminFetch<Partial<GroupPhrasings>>(
    'GET',
    `/admin/filter-insights/phrasings?${q}`,
  )
  return {
    total_phrasings: num(r?.total_phrasings),
    total_decisions: num(r?.total_decisions),
    returned: num(r?.returned),
    offset: num(r?.offset),
    limit: num(r?.limit),
    has_more: r?.has_more === true,
    phrasings: toArray<Record<string, unknown>>(r?.phrasings).map((x) => ({
      phrasing: typeof x.phrasing === 'string' ? x.phrasing : '',
      decisions: num(x.decisions),
      distinct_jobs: num(x.distinct_jobs),
    })),
  }
}
