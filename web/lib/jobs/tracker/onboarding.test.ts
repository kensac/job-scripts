import { describe, expect, it } from 'vitest'
import { deriveOnboarding } from './onboarding'

// These tests are the feature's ONLY observable on a configured account:
// a complete checklist renders nothing (an explicit product choice), so
// nobody can see it working on a live board. Treat failures here as
// user-visible breakage, not test debt.
describe('deriveOnboarding', () => {
  it('renders complete for a user whose setup already exists (the day-one test)', () => {
    // This user has 10 filters and 5 sources; their checklist must derive
    // complete without any flag ever having been written. If this fails,
    // the checklist is measuring a flag instead of reality.
    const r = deriveOnboarding({
      filterCount: 10,
      hasEnabledSource: true,
      // They have bypass_sponsorship_filter false, which the column's TRUE
      // default makes unambiguous evidence of a past answer. The step
      // must close on that alone, with no pref written.
      sponsorshipAnswered: false,
      sponsorshipHidesFlagged: true,
      dismissed: false,
      hasOwnKey: true,
    })
    expect(r.steps.every((s) => s.done)).toBe(true)
    expect(r.visible).toBe(false)
  })

  it('is exactly the four steps of #301 plus the key step, in order', () => {
    const r = deriveOnboarding({
      filterCount: 0,
      hasEnabledSource: false,
      sponsorshipAnswered: false,
      sponsorshipHidesFlagged: false,
      dismissed: false,
      hasOwnKey: false,
    })
    expect(r.steps.map((s) => s.id)).toEqual([
      'signin',
      'sources',
      'sponsorship',
      'filters',
      'byo_key',
    ])
  })

  it('never reopens the steps #301 removed', () => {
    // profile, bars, identities and digest were deliberately dropped;
    // the digest opt-in and identity confirmation live on preferences
    // only. A step reappearing here is a regression, not a feature.
    const r = deriveOnboarding({
      filterCount: 0,
      hasEnabledSource: false,
      sponsorshipAnswered: false,
      sponsorshipHidesFlagged: false,
      dismissed: false,
      hasOwnKey: false,
    })
    for (const gone of ['profile', 'bars', 'identities', 'digest']) {
      expect(r.steps.some((s) => s.id === gone)).toBe(false)
    }
  })

  it('shows the setup steps undone for a brand-new user', () => {
    const r = deriveOnboarding({
      filterCount: 0,
      hasEnabledSource: false,
      sponsorshipAnswered: false,
      sponsorshipHidesFlagged: false,
      dismissed: false,
      hasOwnKey: false,
    })
    expect(r.visible).toBe(true)
    expect(r.steps.filter((s) => !s.done).map((s) => s.id)).toEqual([
      'sources',
      'sponsorship',
      'filters',
      'byo_key',
    ])
  })

  it('counts sign-in as done for everyone, since only signed-in users can see it', () => {
    // The checklist renders inside the gated /job-tracker segment, so
    // this step can never be open and can never be why the panel shows.
    const r = deriveOnboarding({
      filterCount: 0,
      hasEnabledSource: false,
      sponsorshipAnswered: false,
      sponsorshipHidesFlagged: false,
      dismissed: false,
      hasOwnKey: false,
    })
    expect(r.steps.find((s) => s.id === 'signin')?.done).toBe(true)
  })

  it('is resumable: a half-done setup keeps only the undone steps open', () => {
    const r = deriveOnboarding({
      filterCount: 2,
      hasEnabledSource: false,
      sponsorshipAnswered: true,
      sponsorshipHidesFlagged: false,
      dismissed: false,
      hasOwnKey: true,
    })
    expect(r.visible).toBe(true)
    expect(r.steps.find((s) => s.id === 'filters')?.done).toBe(true)
    expect(r.steps.find((s) => s.id === 'sources')?.done).toBe(false)
  })

  it('is cancellable: dismissal wins regardless of progress', () => {
    const r = deriveOnboarding({
      filterCount: 0,
      hasEnabledSource: false,
      sponsorshipAnswered: false,
      sponsorshipHidesFlagged: false,
      dismissed: true,
      hasOwnKey: false,
    })
    expect(r.visible).toBe(false)
  })

  it('closes the sponsorship step on a declined answer, which storage alone cannot express', () => {
    // "I do not need sponsorship" writes bypass_sponsorship_filter TRUE,
    // which is also the never-asked default. Without the recorded answer
    // the step could never close and the panel would never go away.
    const r = deriveOnboarding({
      filterCount: 1,
      hasEnabledSource: true,
      sponsorshipAnswered: true,
      sponsorshipHidesFlagged: false,
      dismissed: false,
      hasOwnKey: true,
    })
    expect(r.steps.find((s) => s.id === 'sponsorship')?.done).toBe(true)
    expect(r.visible).toBe(false)
  })

  it('leaves the sponsorship step open for a set-up user who was never asked', () => {
    // The whole reason the answer is stored: boards and filters done,
    // bypass true, nothing asked. The panel must still have a job.
    const r = deriveOnboarding({
      filterCount: 10,
      hasEnabledSource: true,
      sponsorshipAnswered: false,
      sponsorshipHidesFlagged: false,
      dismissed: false,
      hasOwnKey: true,
    })
    expect(r.visible).toBe(true)
    expect(r.steps.filter((s) => !s.done).map((s) => s.id)).toEqual([
      'sponsorship',
    ])
  })
})

it('keeps the key step open for a set-up user on the shared key', () => {
  // A shared weekly budget runs out; the step names the way past it and
  // stays until the person adds their own key.
  const r = deriveOnboarding({
    filterCount: 3,
    hasEnabledSource: true,
    sponsorshipAnswered: true,
    sponsorshipHidesFlagged: false,
    dismissed: false,
    hasOwnKey: false,
  })
  expect(r.visible).toBe(true)
  expect(r.steps.filter((s) => !s.done).map((s) => s.id)).toEqual(['byo_key'])
  expect(r.steps.find((s) => s.id === 'byo_key')?.href).toBe('/settings')
})
