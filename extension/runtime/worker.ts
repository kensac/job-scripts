// What a message to the background worker answers when the worker cannot
// take it: the extension was reloaded or updated under an open page ("Extension
// context invalidated", Gusto 2026-09-08), its worker is gone ("No SW",
// Dayforce 2026-11-29), or nothing is listening. The panel turns it into
// "reload this page".
export const STALE = { ok: false, stale: true, status: 0, error: "extension reloaded; reload this page" } as const;

/**
 * Every message from a page script to the background worker goes through
 * here. A failed send settles as STALE and never as an unhandled rejection.
 */
export function toWorker<T = any>(message: unknown): Promise<T | typeof STALE> {
  try {
    return Promise.resolve(chrome.runtime.sendMessage(message)).then(
      (reply) => (reply === undefined ? STALE : reply),
      () => STALE,
    );
  } catch {
    return Promise.resolve(STALE);
  }
}

/** A storage write from a page script, which fails the same way. */
export function storeLocal(items: Record<string, unknown>): void {
  try {
    void Promise.resolve(chrome.storage.local.set(items)).catch(() => {});
  } catch { /* The page keeps working; the preference is not saved. */ }
}
