'use client'

import { useEffect, useState } from 'react'

type Resource<T> =
  | { data: T; loading: false; error: false }
  | { data: null; loading: boolean; error: boolean }

/** Each selection owns its request, including errors and loading state. */
export function useJsonResource<T>(
  url: string | null,
  parse: (payload: unknown) => T,
  revision: number,
): Resource<T> {
  const [result, setResult] = useState<{
    url: string
    revision: number
    value: Resource<T>
  } | null>(null)

  useEffect(() => {
    if (url === null) return
    const controller = new AbortController()
    setResult({
      url,
      revision,
      value: { data: null, loading: true, error: false },
    })
    fetch(url, { signal: controller.signal, cache: 'no-store' })
      .then((response) => {
        if (!response.ok) throw new Error(String(response.status))
        return response.json()
      })
      .then(parse)
      .then((data) => {
        if (!controller.signal.aborted) {
          setResult({
            url,
            revision,
            value: { data, loading: false, error: false },
          })
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) {
          setResult({
            url,
            revision,
            value: { data: null, loading: false, error: true },
          })
        }
      })
    return () => controller.abort()
  }, [url, parse, revision])

  // A new selection must not render the old record before its effect runs.
  if (url === null) return { data: null, loading: false, error: false }
  if (result?.url !== url || result.revision !== revision) {
    return { data: null, loading: true, error: false }
  }
  return result.value
}
