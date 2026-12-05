export interface TrackerUser {
  sub: string
  email: string
  name?: string
}

export interface Grants {
  /** True when this user's Authentik groups grant use of the owner's AI key. */
  owner_key: boolean
  /** True when the user has saved their own OpenAI key. */
  has_byo_key: boolean
  /** Weekly AI token budget for owner-key users; null or 0 = unlimited. */
  weekly_token_budget: number | null
  spent_this_week: number
  key_source: 'byo' | 'owner' | null
  /** Models available while running on the owner's key. */
  owner_key_models?: string[]
  /** The other caps this account runs under; absent on older deployments.
   *  max_age_days is null for an admin, who has no age cap. */
  limits?: { enabled_filters: number; max_age_days: number | null }
}

export interface BootstrapResponse {
  user: TrackerUser
  grants: Grants
}

export type AiProvider =
  'openai' | 'anthropic' | 'xai' | 'deepseek' | 'gemini' | 'openai_compatible'

/**
 * Structured pre-filters, applied instantly in SQL before any AI runs:
 * they gate both board visibility and which jobs AI filters even see.
 * Full-replace semantics on save; an empty object means no filtering.
 */
export interface JobCriteria {
  /** Only postings dated on/after this day (YYYY-MM-DD). */
  date_posted_after?: string | null
  /** A rolling window, 1 to 365 days or null (job-scripts #425): a posting
   *  older than this leaves the board on its own, by the date the board
   *  gave it or the day the catalog first saw it; an acted-on row stays.
   *  Absent on an API predating it, which hides the field. */
  max_age_days?: number | null
  /** Word-boundary matches against each job location (drop on match). */
  excluded_locations?: string[]
  /** Allowlist counterpart (#297): if set, a job must match at least one.
   *  No NULL caveat needed: 100% of active jobs carry locations. */
  included_locations?: string[]
  // There is deliberately no pay criterion. One shipped (#297) and was
  // reverted on the API (#302): 54% of postings state no pay, so a floor
  // either hid them or promised less than it said. Pay rules are written
  // into AI filters, which read what the posting actually says.
}

export interface TrackerSettings {
  /** AG Grid column state blob, passed through the API untouched. */
  column_layout: unknown | null
  /** Schemaless per-user preferences (jsonb passthrough); namespace keys. */
  prefs?: Record<string, unknown> | null
  has_byo_key: boolean
  ai_provider: AiProvider
  ai_base_url: string | null
  ai_model: string | null
  /** Provider-specific knobs; validated server-side (400 INVALID_PARAMS). */
  ai_params: Record<string, unknown> | null
  criteria?: JobCriteria | null
  /**
   * True (the default for new users): all postings show, including ones
   * flagged for clearance/citizenship/no-sponsorship/F1 restrictions.
   * False: those postings are hidden; the opt-in for users who need visa
   * sponsorship.
   */
  bypass_sponsorship_filter: boolean
  /** Daily "new jobs" email; unsubscribe link in every digest. */
  email_digest?: boolean
  /**
   * What will actually run, beside what was chosen (served with the
   * settings): on shared credits a model outside the allowlist is
   * substituted at call time, and reading the choice alone showed a model
   * that never ran. `unavailable_reason` names why nothing would run.
   */
  effective_model?: string | null
  substituted_from?: string | null
  substitution_reason?: string | null
  unavailable_reason?: string | null
  /** Beside the legacy reason (job-scripts #482): a code and an actionable
   *  sentence, both null when configuration is available; absent on
   *  older deployments. The sentence wins when supplied. */
  unavailable_code?: string | null
  unavailable_message?: string | null
  /** How application answers should read, in the person's words; null is
   *  the built-in default (served as default_style on the application
   *  view). Absent on API deployments predating application answers. */
  writing_style?: string | null
  /** The built-in style the drafts use when writing_style is empty; read
   *  only, shown as the editor's placeholder. */
  default_style?: string
}

/**
 * Entitlement-filtered by the API: `providers` contains only what the user's
 * current key can actually run, so the UI renders it as-is with no greying
 * or client-side locking. `addable_providers` drives the bring-your-own-key
 * form (which providers a key may be added for).
 */
export interface ModelCatalog {
  providers: Array<{
    provider: AiProvider
    default_model: string
    models: Array<{
      model: string
      note: string
      /**
       * Whether this caller may run the model (feat/models-eligible).
       * ABSENT means eligible: older deployments list only runnable
       * models, so absence must not grey anything. When false, `reason`
       * carries one of the API's two printable strings verbatim.
       */
      eligible?: boolean
      reason?: string | null
      /** null on any of these means nobody has looked the figure up. It is
       *  an absence, never a zero, and never a free model. */
      context_tokens?: number | null
      rate_in_per_mtok?: number | null
      rate_out_per_mtok?: number | null
      /** Price multiplier, separate from vendor and application capability. */
      batch_discount?: number | null
      vendor_batch_supported?: boolean | null
      batch_available?: boolean
      batch_unavailable_reason?: string | null
      rate_cached_in_per_mtok?: number | null
      cache_write_5m_per_mtok?: number | null
      cache_write_1h_per_mtok?: number | null
      max_output_tokens?: number | null
      pricing_source_url?: string | null
      pricing_verified_on?: string | null
      /** json_schema enforces a shape; json_object only guarantees valid
       *  JSON, so the model can return the wrong fields. */
      structured_output?: string | null
      reasoning_accepts?: string[]
    }>
    /** Which knobs this provider genuinely accepts, derived server-side
     *  from the datasheets. Read it rather than keeping a local map: a
     *  local map is exactly what went stale and lost two providers. */
    params: string[]
  }>
  owner_key_models: string[]
  addable_providers: AiProvider[]
}

export interface UsageSpendDay {
  day: string
  /** Null when the record did not say whose key paid (live filter
   *  answers before 2026-09-13). */
  key_source: string | null
  tokens: number
  calls: number
  /** Server-priced; absent on older API deployments. */
  cost_usd?: number | null
  cached_tokens?: number
  /** Records missing usage or pricing evidence: cost unknown, not zero. */
  unpriced_calls?: number
}
export interface UsageSpendPurpose {
  purpose: string | null
  model: string | null
  tokens: number
  calls: number
  cost_usd?: number | null
  cached_tokens?: number
  /** Null means no grouped record has a known cache-write count. A non-null
   * sum is the known subtotal even when other records remain unknown. */
  cache_write_tokens?: number | null
  cache_write_unknown_calls?: number
  unpriced_calls?: number
}
/** GET /user/gmail/status. available:false (never a 403) when the user's
 *  groups do not include the feature, so the UI renders nothing instead of
 *  handling an error. Three states matter: not connected, connected, and
 *  connected-but-needs_reconnect (Google expired the refresh token; mail
 *  ingest has stopped and reconnecting is the fix). */
export interface GmailStatus {
  /**
   * True when the status could not be READ at all (network, proxy, 5xx),
   * as distinct from a successful read saying the feature is not
   * available. Folding both into available:false would make an outage
   * remove the Gmail panel and tell the reader nothing.
   */
  read_failed?: boolean
  available: boolean
  connected: boolean
  provider: string | null
  account_email: string | null
  scopes: string[]
  needs_reconnect: boolean
  invalid_reason: string | null
  connected_at: string | null
}

/** GET /user/usage: the bootstrap grants plus the caller-scoped spend
 *  aggregates (API #151+; absent on older deployments, so both arrays
 *  default to empty). */
export type UsageInfo = Grants & {
  spend_by_day: UsageSpendDay[]
  spend_by_purpose: UsageSpendPurpose[]
}
