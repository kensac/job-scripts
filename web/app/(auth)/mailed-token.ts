'use client'

import { useSearchParams } from 'next/navigation'
import { useEffect, useState } from 'react'

/**
 * The token a mailed link carries, taken out of the address bar once read:
 * a URL is copied, shared in screenshots, synced to other devices' history
 * and sent as a referrer, and this one signs a person in or sets their
 * password.
 */
export function useMailedToken(): string | null {
  const params = useSearchParams()
  const [token] = useState(() => params.get('token'))
  useEffect(() => {
    if (!token) return
    const url = new URL(window.location.href)
    url.searchParams.delete('token')
    window.history.replaceState(window.history.state, '', url)
  }, [token])
  return token
}
