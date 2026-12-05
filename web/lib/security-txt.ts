/**
 * The instance's security.txt (RFC 9116): where to report a vulnerability.
 *
 * Reports about the software go to the project, whose SECURITY.md says how;
 * an operator who wants reports about their own instance first sets
 * SECURITY_CONTACT (a mailto: or https: URI, several separated by commas).
 */
const PROJECT = 'https://github.com/kensac/job-scripts'
export const PROJECT_POLICY = `${PROJECT}/blob/main/SECURITY.md`
export const PROJECT_CONTACT = `${PROJECT}/security/advisories/new`

/** RFC 9116 asks for an expiry under a year away; the file is written per
 *  request, so it never goes stale. */
const LIFETIME_MS = 180 * 24 * 60 * 60 * 1000

export function securityTxt({
  contact,
  publicUrl,
  basePath,
  now,
}: {
  contact: string | undefined
  publicUrl: string | undefined
  basePath: string
  now: Date
}): string {
  const contacts = (contact ?? '')
    .split(',')
    .map((c) => c.trim())
    .filter(Boolean)
  const lines = [
    ...(contacts.length ? contacts : [PROJECT_CONTACT]).map(
      (c) => `Contact: ${c}`,
    ),
    `Expires: ${new Date(now.getTime() + LIFETIME_MS).toISOString()}`,
    `Policy: ${PROJECT_POLICY}`,
    'Preferred-Languages: en',
  ]
  // Canonical names where the file is served; under a base path it is not
  // at the origin's /.well-known, so it is left out rather than misstated.
  if (publicUrl && !basePath) {
    lines.push(
      `Canonical: ${new URL(publicUrl).origin}/.well-known/security.txt`,
    )
  }
  return lines.join('\n') + '\n'
}
