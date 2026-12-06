'use client'

import { useSearchParams } from 'next/navigation'
import { useEffect, useState } from 'react'

/**
 * The token a mailed link carries in `param`, taken out of the address bar
 * once read: a URL is copied, shared in screenshots, synced to other
 * devices' history and sent as a referrer, and this one signs a person in,
 * sets their password or admits a new account.
 */
export function useMailedToken(param: 'token' | 'invite'): string | null {
  const params = useSearchParams()
  const [token] = useState(() => params.get(param))
  useEffect(() => {
    if (!token) return
    const url = new URL(window.location.href)
    url.searchParams.delete(param)
    window.history.replaceState(window.history.state, '', url)
  }, [param, token])
  return token
}
