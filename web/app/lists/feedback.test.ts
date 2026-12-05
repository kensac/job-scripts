import { describe, expect, it } from 'vitest'
import { feedbackFailure } from './feedback'

/**
 * Every branch keeps the visitor's words; these pin that each refusal is
 * explained as what it is. The intake limits are the service's state and
 * must never read as a fault in the message, and an API without the route
 * must not read as "unknown job list".
 */
describe('feedbackFailure', () => {
  it('explains the hourly limit as the service being busy', () => {
    const why = feedbackFailure(429, {
      detail: { code: 'FEEDBACK_BUSY', message: 'too much feedback' },
    })
    expect(why).toMatch(/try again later/i)
    expect(why).not.toMatch(/too much feedback/)
  })

  it('explains a closed intake', () => {
    expect(
      feedbackFailure(503, {
        detail: { code: 'FEEDBACK_CLOSED', message: 'x' },
      }),
    ).toMatch(/switched off/i)
  })

  it('names the contact field when the address is refused', () => {
    expect(
      feedbackFailure(422, {
        detail: [{ loc: ['body', 'contact'], msg: 'Value error' }],
      }),
    ).toMatch(/email address/i)
  })

  it('names the message when it is refused', () => {
    expect(
      feedbackFailure(422, {
        detail: [{ loc: ['body', 'message'], msg: 'too long' }],
      }),
    ).toMatch(/4,000 characters/)
  })

  it('passes a structured refusal message through', () => {
    expect(
      feedbackFailure(400, {
        detail: { code: 'MESSAGE_REQUIRED', message: 'say what is wrong' },
      }),
    ).toBe('say what is wrong')
  })

  it('reads a route the API does not have yet as unavailable, not missing', () => {
    expect(feedbackFailure(404, { detail: 'Not Found' })).toMatch(
      /not available/i,
    )
  })

  it('does not call a framework refusal other than 404 a missing route', () => {
    expect(feedbackFailure(405, { detail: 'Method Not Allowed' })).not.toMatch(
      /not available/i,
    )
  })

  it('names a refused kind', () => {
    expect(
      feedbackFailure(422, { detail: [{ loc: ['body', 'kind'], msg: 'x' }] }),
    ).toMatch(/reload/i)
  })

  it('reads an unreachable API as not sent', () => {
    expect(feedbackFailure(503, null)).toMatch(/not sent/i)
  })
})
