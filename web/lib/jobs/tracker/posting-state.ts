import type { JobRow } from './types'

/**
 * What we can honestly say about whether a posting is still live.
 *
 * Two fields carry the answer and they are not interchangeable:
 *
 * - `active` is FEED state. Ingest writes whatever the board reported
 *   (`active = EXCLUDED.active`) and nothing ever clears it, so it means "the
 *   board still lists this", and it is not comparable across sources: every
 *   jobright_* board reads ~100% active while fulltime reads ~15%. That is
 *   feed format, not employer behaviour.
 * - `closed_verdict` is the `closed` check, an AI verdict against the posting
 *   URL. It observes the POSTING and runs uniformly across boards, so it is
 *   the only one of the two that can support a claim about the role.
 *
 * Hence the four cases. The one that matters is that "never checked" stays
 * distinct from "checked and closed": of 478 rows the feed flag marked dead,
 * 1 was confirmed closed, 114 were confirmed OPEN, and 363 had never been
 * checked. Collapsing null into closed is exactly how a live job comes to be
 * flagged dead on the board.
 *
 * `closed_verdict` is absent on API deployments from before the field
 * shipped, and absent has the same meaning as null (nobody looked), so no
 * feature detection is needed beyond the nullish check.
 */
export type PostingState =
  /** The closed check observed the posting gone. Safe to assert. */
  | 'closed'
  /** The board stopped listing it and nobody has checked the posting. */
  | 'unlisted'
  /** Nothing worth reporting: it is open, or still listed and unchecked. */
  | null

export function postingState(
  job: Pick<JobRow, 'active' | 'closed_verdict'>,
): PostingState {
  if (job.closed_verdict === 'closed') return 'closed'
  if (job.closed_verdict === 'open') return null
  return job.active === false ? 'unlisted' : null
}
