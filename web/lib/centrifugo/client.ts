import { Centrifuge } from 'centrifuge'
import { BASE_PATH } from '@/lib/base-path'

/**
 * Browser-side Centrifugo connection factory. The WS endpoint is public, so it
 * lives in a NEXT_PUBLIC_ var; the connection token is fetched from our own API
 * route (which signs it with the server-only HMAC secret). `getToken` is called
 * both on initial connect and whenever the token needs refreshing.
 */

const WS_URL = process.env.NEXT_PUBLIC_CENTRIFUGO_WS_URL

async function fetchConnectionToken(): Promise<string> {
  const res = await fetch(`${BASE_PATH}/realtime/connection-token`, {
    cache: 'no-store',
  })
  if (!res.ok) {
    throw new Error(`Failed to fetch Centrifugo token: HTTP ${res.status}`)
  }
  const { token } = (await res.json()) as { token: string }
  return token
}

/**
 * Create a configured (but not yet connected) Centrifuge client. Call
 * `.connect()` to open the socket and `.disconnect()` to tear it down, the
 * useCentrifugo hook manages that lifecycle for React callers.
 */
function createCentrifuge(): Centrifuge {
  if (!WS_URL) {
    throw new Error('NEXT_PUBLIC_CENTRIFUGO_WS_URL is not set')
  }
  return new Centrifuge(WS_URL, {
    getToken: fetchConnectionToken,
  })
}

let shared: Centrifuge | null = null

/**
 * Lazily create and connect a single shared client. Centrifugo multiplexes
 * many channel subscriptions over one WebSocket, so the whole app should reuse
 * this rather than opening a connection per component.
 */
export function getCentrifuge(): Centrifuge {
  if (!shared) {
    shared = createCentrifuge()
    shared.connect()
  }
  return shared
}
