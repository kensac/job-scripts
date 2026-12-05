/**
 * Counts link to the rows they counted.
 *
 * Everything this depended on is settled. `reason_group`, `evidence_missing`
 * and `prompt_hash` are merged (API #159, #161, #173) and provably in the
 * running build, traced by RepoDigest to a commit ahead of #173's merge
 * rather than inferred from deploy timing. The link below carries the full
 * scope, and the API side has a test asserting a link built exactly this way
 * returns a row total equal to the group count it came from.
 *
 * WHY THE SCOPE IS NOT OPTIONAL: every count here belongs to ONE prompt
 * version, so a group's 1,497 is 1,497 of that version's rejections. Drop
 * prompt_hash and the link silently widens to the same reason group across
 * every version, which looks like a working link and is not. check_type
 * looks redundant beside it, since every row with a prompt_hash is custom,
 * but it is what matches idx_ai_queries_prompt_hash (check_type,
 * prompt_hash) and lets the index narrow before the reason regex runs.
 * Removing either is a silent regression, not a tidy.
 *
 * VERIFIED ON THE PRODUCTION CORPUS: all 117 (prompt version, group) pairs
 * agree, 13 versions across 9 groups, zero mismatches. The sibling case is
 * the meaningful one: the two pay_tier_200 versions return 845 and 159 for
 * pay_undisclosed under the same NAME, where an unscoped link would have
 * opened 1,004 rows against either count.
 *
 * That settles the numeric claim only. It compares what the aggregate
 * computes in Python against what the drill predicate selects in SQL, so it
 * does NOT cover this component's rendering, the link the browser actually
 * emits, or the proxy in between; those are checked by reading both ends,
 * not by observation. If a count and its rows disagree, it is therefore
 * most likely in that untested stretch, and it is a real defect rather than
 * a deployment question. This diagnoses it:
 *   1. Note the group count, the responses total, and the URL.
 *   2. Compare them BEFORE changing anything: the three together say which
 *      of the count, the query and the scope is wrong, and that is hard to
 *      reconstruct after a fix attempt.
 *   3. The telling case is a large group on a prompt version with siblings
 *      (a name spanning several prompts), because that is where a lost
 *      scope shows up loudest rather than subtly.
 *
 * The drill query is a regex over `reason` and is not instant. With
 * check_type and prompt_hash present the index narrows it to one prompt
 * version first; slowness there is that regex, not a symptom.
 */

/** The rows behind a count, scoped exactly as the count was (see above). */
export function drillHref(
  promptHash: string,
  opts: { group?: string; evidenceMissing?: boolean } = {},
): string {
  const q = new URLSearchParams({
    check: 'custom',
    status: 'rejected',
    prompt_hash: promptHash,
  })
  if (opts.group) q.set('reason_group', opts.group)
  if (opts.evidenceMissing) q.set('evidence_missing', 'true')
  return `/admin?${q.toString()}`
}
