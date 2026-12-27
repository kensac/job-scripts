import { useCallback, useState } from 'react'

/**
 * How many rows this visit took off a served list since `page`, its latest
 * response, was read, and the call that counts one more.
 *
 * That response's total still counts them, so a header subtracts this. Any
 * later response (a refresh, another filter, the next page) has already
 * left them out, so the count belongs to the response and starts again
 * with the next one, instead of being reset wherever a read is asked for.
 */
export function useTakenOff(page: unknown): [number, () => void] {
  const [taken, setTaken] = useState({ page, n: 0 })
  const take = useCallback(
    () => setTaken((t) => ({ page, n: (t.page === page ? t.n : 0) + 1 })),
    [page],
  )
  return [taken.page === page ? taken.n : 0, take]
}
