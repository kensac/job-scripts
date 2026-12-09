import type { Operation } from "../runtime/operation";
import { SAVE_EVENT, SAVE_PROBE } from "../runtime/ashby-save-events";

// A safety deadline, not an assumption about when a save has completed.
const SAVE_DEADLINE_MS = 30_000;

/** A field whose value the site did not confirm it saved, and why. */
export interface UnconfirmedSave {
  key: string;
  error: string;
}

// Ashby saves each answer on its own request (ApiSetFormValue, one path per
// request) as the control commits. The fill writes the next control while
// the last one's save is in flight and collects the receipts, rather than
// waiting out a round trip per field: saves to different paths overlap when
// a person tabs through the form too. Checked on a live form on 2026-12-08:
// five rounds of four or five overlapping saves answered in every order, and
// the form state the next save returned held every value each time. Two
// saves of one path never overlap, because their responses could land in
// either order and the later write is the one that must stand.
export class AshbySaves {
  private readonly pending = new Map<string, Promise<void>>();
  private readonly unconfirmed = new Map<string, string>();

  constructor(private readonly operation: Operation) {}

  /**
   * Writes one control and starts watching for the site's save of `path`.
   * True when the write landed; settle() says whether the site saved it.
   */
  async save(key: string, path: string, write: () => Promise<boolean>): Promise<boolean> {
    const earlier = this.pending.get(path);
    if (earlier) await this.operation.wait(earlier);
    this.unconfirmed.delete(key);
    const { written, receipt } = await watchSave(path, this.operation, write);
    if (!written) return false;
    const settled = receipt.then(
      () => undefined,
      (error: unknown) => {
        if (!this.operation.signal.aborted) this.unconfirmed.set(key, error instanceof Error ? error.message : String(error));
      },
    );
    this.pending.set(path, settled);
    void settled.finally(() => { if (this.pending.get(path) === settled) this.pending.delete(path); });
    return true;
  }

  /** Waits for every save in flight; the fields the site did not confirm. */
  async settle(): Promise<UnconfirmedSave[]> {
    while (this.pending.size) await this.operation.wait(Promise.all(this.pending.values()));
    const out = [...this.unconfirmed].map(([key, error]) => ({ key, error }));
    this.unconfirmed.clear();
    return out;
  }
}

/**
 * Listens for the site's save of `path`, then writes. The receipt resolves
 * once the site accepted the save and rejects when it refused it, sent none
 * before the deadline, or the operation stopped.
 */
async function watchSave(path: string, operation: Operation, write: () => Promise<boolean>): Promise<{ written: boolean; receipt: Promise<void> }> {
  let ready = false;
  let requestId: number | undefined;
  let state = "no save request observed";
  let finish: (ok: boolean) => void = () => {};
  const accepted = new Promise<boolean>(resolve => { finish = resolve; });
  const listener = (event: Event) => {
    try {
      const data = JSON.parse((event as CustomEvent).detail);
      if (data.phase === "ready") ready = true;
      if (data.path !== path) return;
      if (data.phase === "started") {
        requestId = data.id;
        state = "save response timed out";
      } else if (requestId !== undefined && data.id === requestId) {
        state = data.phase === "accepted" ? "accepted" : "save request failed";
        finish(data.phase === "accepted");
      }
    } catch { /* Page messages are untrusted and carry no extension authority. */ }
  };
  const signal = operation.signal;
  const stopped = () => finish(false);
  let timer: ReturnType<typeof setTimeout> | undefined;
  document.addEventListener(SAVE_EVENT, listener);
  signal.addEventListener("abort", stopped, { once: true });
  const receipt = accepted.then(ok => {
    clearTimeout(timer);
    document.removeEventListener(SAVE_EVENT, listener);
    signal.removeEventListener("abort", stopped);
    if (signal.aborted) throw signal.reason;
    if (!ok) throw new Error(`The application site did not confirm this field was saved (${state}). Review it before submitting.`);
  });
  // A receipt nobody awaits (the write threw, or wrote nothing) must not
  // surface as an unhandled rejection.
  receipt.catch(() => {});
  try {
    document.dispatchEvent(new Event(SAVE_PROBE));
    if (!ready) throw new Error("Reload this application page to enable field-save confirmation.");
    timer = setTimeout(() => finish(false), SAVE_DEADLINE_MS);
    const written = await write();
    if (!written) finish(true);
    return { written, receipt };
  } catch (error) {
    finish(false);
    throw error;
  }
}
