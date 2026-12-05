/**
 * Which of the four states a data surface is actually in.
 *
 * What matters is PRECEDENCE. A page that asks "is the data null?" before
 * "did the request fail?" renders a skeleton forever on a failed fetch,
 * because the answer to the first question is yes in both cases.
 *
 * So failure is checked FIRST here, deliberately, and that ordering is the
 * substance of this function rather than an implementation detail. A
 * skeleton claims the answer is still coming; once the request has failed
 * that claim is false, and it is false whether or not any data arrived
 * earlier.
 *
 * `empty` is separated from `error` for the same reason kit's EmptyText is
 * separated from LoadState: "there is nothing" and "we could not find out"
 * are opposite claims, and rendering one for the other tells a user their
 * pipeline is clear when the API is down.
 */
export type LoadPhase = 'error' | 'loading' | 'empty' | 'loaded'

export function loadPhase(input: {
  /** A request behind this surface rejected, or returned a non-ok status. */
  failed: boolean
  /** Whether the surface has data yet. Null and undefined both mean no. */
  data: unknown
  /**
   * Whether the data that DID arrive represents nothing. Only consulted once
   * there is data, so an empty state can never be reached by a failure.
   */
  isEmpty?: boolean
}): LoadPhase {
  // First, always. Stale data does not make a failed refresh a success, and
  // absent data does not make it a load still in progress.
  if (input.failed) return 'error'
  if (input.data === null || input.data === undefined) return 'loading'
  return input.isEmpty ? 'empty' : 'loaded'
}
