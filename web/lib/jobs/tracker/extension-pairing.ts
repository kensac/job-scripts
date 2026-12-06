/**
 * The Set up the extension page's half of pairing the browser extension
 * with this Job Tracker (job-scripts extension/README.md, "Connect it").
 * The extension's half is its instance bridge
 * (extension/runtime/instance-bridge.ts), a content script that runs on a
 * page carrying `<meta name="job-tracker-instance">` and talks to it with
 * `window.postMessage` on the page's own origin:
 *
 *   page -> extension  {source: "job-tracker-setup", type: "status"}
 *                      {source: "job-tracker-setup", type: "pair", token}
 *   extension -> page  {source: "job-tracker-apply", type: "status",
 *                       installed, version, connected, paired, signedIn, error?}
 *                      {source: "job-tracker-apply", type: "pair",
 *                       outcome: "opened" | "refused" | "paired" | "declined", error?}
 *
 * The bridge runs once, when the page loads as a document. A page reached
 * by client-side navigation never hears from it, which reads the same as an
 * extension that is not installed; the page says to reload in that case.
 */

export const PAGE_SOURCE = 'job-tracker-setup'
export const EXTENSION_SOURCE = 'job-tracker-apply'
export const INSTANCE_META = 'job-tracker-instance'

/** The newest release's extension build (release-extension.yml). */
export const EXTENSION_ZIP =
  'https://github.com/kensac/job-scripts/releases/latest/download/job-tracker-apply.zip'

/** How long the page waits for the bridge before saying it is not there. */
export const BRIDGE_WAIT_MS = 1500

export interface ExtensionStatus {
  version: string | null
  /** The extension talks to this Job Tracker. */
  connected: boolean
  /** It does so with a personal access token (not a preset build's cookie). */
  paired: boolean
  /** This Job Tracker accepts it: null when the extension could not tell. */
  signedIn: boolean | null
  error: string | null
}

export type PairOutcome = 'opened' | 'refused' | 'paired' | 'declined'

export type ExtensionMessage =
  | ({ type: 'status' } & ExtensionStatus)
  | { type: 'pair'; outcome: PairOutcome; error: string | null }

const OUTCOMES: readonly PairOutcome[] = [
  'opened',
  'refused',
  'paired',
  'declined',
]

const text = (v: unknown): string | null =>
  typeof v === 'string' && v ? v : null

/**
 * The extension's message in a `message` event, or null for anything else:
 * another window or origin, another sender, or a shape the bridge does not
 * send.
 */
export function readExtensionMessage(
  event: Pick<MessageEvent, 'source' | 'origin' | 'data'>,
  win: Pick<Window, 'location'>,
): ExtensionMessage | null {
  if (event.source !== win || event.origin !== win.location.origin) return null
  const data = event.data as Record<string, unknown> | null
  if (!data || typeof data !== 'object' || data.source !== EXTENSION_SOURCE) {
    return null
  }
  if (data.type === 'status') {
    return {
      type: 'status',
      version: text(data.version),
      connected: data.connected === true,
      paired: data.paired === true,
      signedIn: typeof data.signedIn === 'boolean' ? data.signedIn : null,
      error: text(data.error),
    }
  }
  if (data.type === 'pair' && OUTCOMES.includes(data.outcome as PairOutcome)) {
    return {
      type: 'pair',
      outcome: data.outcome as PairOutcome,
      error: text(data.error),
    }
  }
  return null
}

type Poster = Pick<Window, 'postMessage' | 'location'>

/** Ask the bridge for the extension's status; it answers with a status message. */
export function askStatus(win: Poster): void {
  win.postMessage({ source: PAGE_SOURCE, type: 'status' }, win.location.origin)
}

/** Hand the bridge a token for this browser; it answers with pair messages. */
export function askPair(win: Poster, token: string): void {
  win.postMessage(
    { source: PAGE_SOURCE, type: 'pair', token },
    win.location.origin,
  )
}

const PLATFORMS: [RegExp, string][] = [
  [/CrOS/, 'ChromeOS'],
  [/Android/, 'Android'],
  [/Mac/, 'macOS'],
  [/Win/, 'Windows'],
  [/Linux/, 'Linux'],
]

/**
 * The name the token is created under, so the person can tell in the list
 * which browser holds it: the extension is a Chrome one, so the platform
 * and the day are what tell two of them apart.
 */
export function tokenName(userAgent: string, now: Date): string {
  const platform = PLATFORMS.find(([re]) => re.test(userAgent))?.[1]
  const day = now.toISOString().slice(0, 10)
  return `Extension in Chrome${platform ? ` on ${platform}` : ''}, ${day}`
}

const LOOPBACK = new Set(['localhost', '127.0.0.1', '[::1]'])

/** Plain http to another machine: a token sent there crosses the network unencrypted. */
export function unencrypted(location: Pick<Location, 'protocol' | 'hostname'>) {
  return location.protocol === 'http:' && !LOOPBACK.has(location.hostname)
}

const first = (v: string | null) => v?.split(',')[0]?.trim() || null

/**
 * The origin a request reached this app at, from the headers the proxy in
 * front of it set, else its Host. The setup page names its Job Tracker by
 * it, and the extension's bridge acts only on a page whose own origin that
 * is, so it has to be the address in the person's address bar rather than a
 * configured one they may not have used.
 */
export function requestOrigin(h: Pick<Headers, 'get'>): string | null {
  const host = first(h.get('x-forwarded-host')) ?? first(h.get('host'))
  if (!host) return null
  const hostname = host.replace(/:\d+$/, '')
  const proto =
    first(h.get('x-forwarded-proto')) ??
    (LOOPBACK.has(hostname) ? 'http' : 'https')
  if (proto !== 'http' && proto !== 'https') return null
  // A host and an optional port, nothing that could carry a path or
  // credentials into the URL.
  if (!/^[A-Za-z0-9.-]+(:\d+)?$|^\[[0-9A-Fa-f:.]+\](:\d+)?$/.test(host)) {
    return null
  }
  try {
    return new URL(`${proto}://${host}`).origin
  } catch {
    return null
  }
}
