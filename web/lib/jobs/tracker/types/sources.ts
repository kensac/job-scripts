export interface JobSource {
  name: string
  /** One-line plain-English explanation shown in the UI. */
  description: string
  enabled: boolean
  /** Board format (greenhouse, lever, ashby, workday, smartrecruiters,
   *  oracle, workable, markdown, sheet_era; never enumerated client-side).
   *  Absent until the API adds it to GET /sources; read by
   *  presence, and the UI simply lacks format labels until then. */
  kind?: string
  /** The employer, for a single company's board; absent for aggregators
   *  and on API deployments predating the field. */
  company?: string
  /** Active bundles this source belongs to, sorted. Absent on API
   *  deployments predating it; presence also signals that the delta
   *  subscription write (PATCH /user/sources) exists, since the two ship
   *  in the same API change. */
  groups?: string[]
  /** False for a board the catalog has switched off that this person still
   *  holds: it renders greyed and can be left but not joined. Absent on
   *  API deployments that list active boards only. */
  active?: boolean
}

export interface SourceRequest {
  /** The live API issues numeric ids; treat as opaque. */
  id: string | number
  url: string
  note: string | null
  status: 'open' | 'added' | 'dismissed'
  resolution_note: string | null
  created_at: string
}

export interface SourceGroup {
  name: string
  members: string[]
  description: string
  /** True when every member source is currently enabled. */
  subscribed: boolean
}
