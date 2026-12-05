// Rows, counts and echoed filters belong to the same dataset. A retired grid
// window must not replace any of them after a filter change or refresh.
export function createWindowRequests() {
  let dataset: string | undefined
  const windows = new Map<number, symbol>()
  // Reads still on the wire, retired or not, and what waits for them.
  let inFlight = 0
  let waiting: Array<() => void> = []
  return {
    invalidate() {
      windows.clear()
      dataset = undefined
    },
    begin(key: string, offset: number) {
      if (dataset !== key) {
        windows.clear()
        dataset = key
      }
      const request = Symbol()
      windows.set(offset, request)
      inFlight += 1
      return () => windows.get(offset) === request
    },
    // Called once per begin, when its response or failure has arrived.
    end() {
      inFlight = Math.max(0, inFlight - 1)
      if (inFlight > 0) return
      const run = waiting
      waiting = []
      for (const fn of run) fn()
    },
    // Runs fn once every read now on the wire has landed. Retiring a read
    // that is about to land costs the page a whole second load, so a
    // reconcile that publishes nothing new waits for it instead.
    afterReads(fn: () => void) {
      if (inFlight === 0) fn()
      else waiting.push(fn)
    },
  }
}
