/**
 * Credentials that ride in a URL's query: the mailed sign-up and reset
 * tokens, and a single sign-on return's code and state. Analytics records
 * the page's URL (and the referrer's) on every event, so these are blanked
 * before an event leaves the browser.
 */
const SECRET_PARAMS = /([?&#](?:token|code|state)=)[^&#\s"']+/gi

export function redactUrl(text: string): string {
  return text.replace(SECRET_PARAMS, '$1[redacted]')
}

/** Every string in an event's properties, nested ones included. */
export function redactProperties<T>(value: T): T {
  if (typeof value === 'string') return redactUrl(value) as T
  if (Array.isArray(value)) return value.map(redactProperties) as T
  if (value && typeof value === 'object') {
    return Object.fromEntries(
      Object.entries(value).map(([k, v]) => [k, redactProperties(v)]),
    ) as T
  }
  return value
}
