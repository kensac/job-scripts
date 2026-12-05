import 'server-only'

/**
 * Local development only, until the API's own sign-in (/v1/auth/*) is in
 * the API this app runs against: a dev server can act as one person of the
 * generated corpus through the API's trusted-proxy headers. Delete this
 * file and its two callers once the API issues sessions.
 *
 * Off unless every value is set, and never in a production build, so no
 * deployed instance can carry a service token in this path.
 *
 *   JOBTRACKER_DEV_SERVICE_TOKEN  the API's JOBTRACKER_SERVICE_TOKEN
 *                                 (`make dev-api` uses dev-token)
 *   JOBTRACKER_DEV_USER_SUB       a sub that exists in the corpus
 *   JOBTRACKER_DEV_USER_EMAIL     its email
 *   JOBTRACKER_DEV_USER_GROUPS    comma-separated groups
 */
export function devIdentityHeaders(): Record<string, string> {
  if (process.env.NODE_ENV === 'production') return {}
  const token = process.env.JOBTRACKER_DEV_SERVICE_TOKEN
  const sub = process.env.JOBTRACKER_DEV_USER_SUB
  const email = process.env.JOBTRACKER_DEV_USER_EMAIL
  if (!token || !sub || !email) return {}
  return {
    'X-Service-Token': token,
    'X-User-Sub': sub,
    'X-User-Email': email,
    'X-User-Groups': process.env.JOBTRACKER_DEV_USER_GROUPS ?? '',
  }
}

export function devIdentityActive(): boolean {
  return Object.keys(devIdentityHeaders()).length > 0
}
