'use client'

import { useEffect, useState } from 'react'
import { BASE_PATH } from '@/lib/base-path'
import { type SignInMethods, signInMethods } from '@/lib/identity/client'

export type Methods =
  | { state: 'loading' }
  | { state: 'error'; error: unknown }
  | { state: 'loaded'; methods: SignInMethods }

/** How this instance lets people in, read once per page. */
export function useSignInMethods(): Methods {
  const [methods, setMethods] = useState<Methods>({ state: 'loading' })
  useEffect(() => {
    let live = true
    signInMethods().then(
      (m) => live && setMethods({ state: 'loaded', methods: m }),
      (error) => live && setMethods({ state: 'error', error }),
    )
    return () => {
      live = false
    }
  }, [])
  return methods
}

/** A full load, not a client navigation: the layouts read the session the
 *  API just set from the request's cookie. */
export function enter(path: string) {
  // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- a full load on purpose: no state of the signed-in app may outlive its session
  window.location.assign(`${BASE_PATH}${path}`)
}
