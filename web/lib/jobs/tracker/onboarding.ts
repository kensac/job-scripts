/**
 * Onboarding state, DERIVED and never stored.
 *
 * "Has this user set up filters" is user_filters having rows; "have they
 * picked boards" is user_sources having rows. That gives resumable and
 * cancellable for free: skipping is not clicking, resuming is the list
 * still being there, and a step disappears when the thing is actually
 * done rather than when something marked it done. A stored step counter
 * can desync from reality; a derived one cannot (the same property as
 * the pipeline's stage_for never being stored).
 *
 * The two things that are FACTS rather than inferences, the user's own
 * answers, are the only things that persist (settings prefs jsonb): the
 * dismissal, and the sponsorship answer (see below).
 *
 * FIVE STEPS, no others: the four of #301 and, added 2026-09-08 at
 * the maintainer's ask, the person's own OpenAI key. The profile, pay-bar,
 * identity and digest steps were deliberately removed: the digest opt-in
 * and the identity confirmation still exist on /job-tracker/preferences,
 * they just no longer have an onboarding prompt. That is the ticket's
 * call. The key step exists because a new account shares a weekly token
 * budget with everyone and a first filter pass over the whole catalog
 * can spend it; the step says so and points at the way past it.
 *
 * NOTE FOR FUTURE READERS: a complete checklist renders NOTHING, by
 * an explicit product choice, so on a configured account this feature is
 * invisible and the derivation tests in onboarding.test.ts are its ONLY
 * observable. If you are looking for the checklist on a live board and
 * cannot find it, that is it working.
 */

export interface OnboardingStep {
  id: string
  label: string
  hint: string
  /** Absent on steps answered inline (kind 'choice'), and on 'signin',
   *  which is already satisfied by being here at all. */
  href?: string
  /** 'choice' renders the answer controls in the row itself. */
  kind?: 'choice'
  done: boolean
}

export interface OnboardingInput {
  /** The user's saved filters (row count is the fact). */
  filterCount: number
  /** Whether any source row exists for this user (user_sources). */
  hasEnabledSource: boolean
  /**
   * The sponsorship step cannot be fully derived, for the same reason
   * the digest step could not: bypass_sponsorship_filter is a NOT NULL
   * boolean defaulting TRUE (never-asked hides nothing), so "never
   * asked" and "asked, and I do not need sponsorship" are the same
   * stored value. The answer is therefore itself a fact: a prefs key
   * written when the user answers.
   */
  sponsorshipAnswered: boolean
  /**
   * bypass_sponsorship_filter === false, i.e. the user is hiding roles
   * that want citizenship, a clearance, or that do not sponsor. Only
   * reachable by choosing it (the column defaults true), so it is
   * unambiguous evidence of a past answer and closes the step unasked.
   */
  sponsorshipHidesFlagged: boolean
  /** The persisted dismissal, the user's answer. */
  dismissed: boolean
  /** settings.has_byo_key: the person runs on their own key. */
  hasOwnKey: boolean
}

export function deriveOnboarding(input: OnboardingInput): {
  steps: OnboardingStep[]
  /** False when dismissed or when every step is done: a finished
   *  checklist has no job on a working board. */
  visible: boolean
} {
  const steps: OnboardingStep[] = [
    {
      // Always satisfied: the checklist only renders inside the gated
      // /job-tracker segment, so anyone reading it is signed in. It is
      // here for orientation (the ticket's step one) and can never be
      // the reason the panel shows.
      id: 'signin',
      label: 'Sign in',
      hint: 'Your board, filters, and mail belong to your account.',
      done: true,
    },
    {
      id: 'sources',
      label: 'Pick your job boards',
      hint: 'Only boards you subscribe to feed the tracker.',
      href: '/sources',
      done: input.hasEnabledSource,
    },
    {
      id: 'sponsorship',
      label: 'Answer whether you need visa sponsorship',
      // The honest sentence has TWO halves. _VISIBILITY keeps a posting
      // only when the clearance check EXISTS AND PASSED, so answering
      // yes hides the flagged postings AND every posting nobody has
      // checked yet (measured: 2,513 flagged, 931 unchecked, 11.2% of
      // the pool removed with no finding against it). Naming only the
      // flagged half is a gap the reader cannot detect from the screen.
      hint: 'If you do, postings that require citizenship or a clearance, or that say they do not sponsor, are kept off your board, along with postings we have not been able to check yet.',
      kind: 'choice',
      done: input.sponsorshipAnswered || input.sponsorshipHidesFlagged,
    },
    {
      id: 'filters',
      label: 'Set up AI filters',
      hint: 'Adopt a preset or write your own; one filter runs at a time, so put every condition in it. Filters decide which new postings reach your board.',
      href: '/filters',
      done: input.filterCount > 0,
    },
    {
      id: 'byo_key',
      label: 'Add your own OpenAI key',
      hint: 'Without one you share a weekly token budget with every other user, and your first filter pass over the whole catalog can use it up; when it is spent, filters stop until the weekly reset. Your own key has no cap and is billed to you.',
      // The key form is on AI & keys, not Preferences.
      href: '/settings',
      done: input.hasOwnKey,
    },
  ]
  return {
    steps,
    visible: !input.dismissed && steps.some((s) => !s.done),
  }
}
