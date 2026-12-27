import type { ManagedBoard, ManagedBoardPatch } from '@/app/admin/lib/api'

/** '' for a blank field is what every draft below starts from; a comma
 *  list round-trips through this pair without inventing a delimiter the
 *  API never asked for. */
function listToText(v: string[] | undefined): string {
  return (v ?? []).join(', ')
}
function textToList(v: string): string[] {
  return v
    .split(',')
    .map((s) => s.trim())
    .filter((s) => s !== '')
}

export interface Draft {
  slug: string
  name: string
  description: string
  prompt: string
  requestedModel: string
  executionMode: string
  onAmbiguous: string
  failClosed: boolean
  bypassSponsorship: boolean
  datePostedAfter: string
  maxAgeDays: string
  excludedLocations: string
  includedLocations: string
  sources: string
}

export function draftFrom(b: ManagedBoard): Draft {
  return {
    slug: b.slug,
    name: b.name,
    description: b.description,
    prompt: b.prompt,
    requestedModel: b.requested_model,
    executionMode: b.execution_mode,
    onAmbiguous: b.on_ambiguous,
    failClosed: b.fail_closed,
    bypassSponsorship: b.bypass_sponsorship_filter,
    datePostedAfter: b.criteria.date_posted_after ?? '',
    maxAgeDays:
      typeof b.criteria.max_age_days === 'number'
        ? String(b.criteria.max_age_days)
        : '',
    excludedLocations: listToText(b.criteria.excluded_locations),
    includedLocations: listToText(b.criteria.included_locations),
    sources: listToText(b.sources),
  }
}

/** Only the keys that actually changed, in the PATCH's own vocabulary
 *  (never a key that did not change, never a null). `criteria` and
 *  `sources` travel whole when anything under them moved: the API's
 *  contract is "omit to leave alone", not "merge what's given". */
export function diffPatch(
  loaded: ManagedBoard,
  d: Draft,
): Omit<ManagedBoardPatch, 'expected_revision'> {
  const out: Omit<ManagedBoardPatch, 'expected_revision'> = {}
  if (d.slug !== loaded.slug) out.slug = d.slug
  if (d.name !== loaded.name) out.name = d.name
  if (d.description !== loaded.description) out.description = d.description
  if (d.prompt !== loaded.prompt) out.prompt = d.prompt
  if (d.requestedModel !== loaded.requested_model)
    out.requested_model = d.requestedModel
  if (d.executionMode !== loaded.execution_mode)
    out.execution_mode = d.executionMode
  if (d.onAmbiguous !== loaded.on_ambiguous) out.on_ambiguous = d.onAmbiguous
  if (d.failClosed !== loaded.fail_closed) out.fail_closed = d.failClosed
  if (d.bypassSponsorship !== loaded.bypass_sponsorship_filter)
    out.bypass_sponsorship_filter = d.bypassSponsorship

  const maxAge = d.maxAgeDays.trim() === '' ? null : Number(d.maxAgeDays)
  // The PATCH replaces `criteria` whole, so a criterion this form has no
  // field for (`included_terms`) rides along from the loaded board; left
  // out, saving any other criterion would reset it to empty.
  const criteria = {
    ...loaded.criteria,
    date_posted_after:
      d.datePostedAfter.trim() === '' ? null : d.datePostedAfter,
    max_age_days: Number.isFinite(maxAge) ? maxAge : null,
    excluded_locations: textToList(d.excludedLocations),
    included_locations: textToList(d.includedLocations),
  }
  const savedCriteria = {
    ...loaded.criteria,
    date_posted_after: loaded.criteria.date_posted_after ?? null,
    max_age_days: loaded.criteria.max_age_days ?? null,
    excluded_locations: loaded.criteria.excluded_locations ?? [],
    included_locations: loaded.criteria.included_locations ?? [],
  }
  if (JSON.stringify(criteria) !== JSON.stringify(savedCriteria)) {
    out.criteria = criteria
  }

  const sources = textToList(d.sources)
  if (JSON.stringify(sources) !== JSON.stringify(loaded.sources)) {
    out.sources = sources
  }
  return out
}
