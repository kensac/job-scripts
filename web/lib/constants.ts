/**
 * The URL this instance is served from, base path included: the same
 * JOBTRACKER_PUBLIC_URL the API builds its mail and OAuth links from
 * (#1836, "Instance URL"). Absolute links that leave the page (a shared
 * list's address, its Open Graph URL) are built from it. Empty when unset,
 * which leaves those links relative to wherever the page was opened.
 */
export const WEBSITE_URL = (process.env.JOBTRACKER_PUBLIC_URL ?? '').replace(
  /\/+$/,
  '',
)
