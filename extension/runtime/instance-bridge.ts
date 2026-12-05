// The extension's side of a Job Tracker's setup page (README, "Connect it").
//
// The page names the instance it belongs to in
// `<meta name="job-tracker-instance" content="<instance URL>">`; on any page
// without it, or whose meta names another origin, this does nothing at all.
// On a setup page it posts the extension's status to the page as soon as it
// runs, again whenever the page asks, comes back into view, or the
// connection changes, and passes on the page's pairing request. Messages go
// through window.postMessage on the page's own origin:
//
//   page -> extension  {source: "job-tracker-setup", type: "status"}
//                      {source: "job-tracker-setup", type: "pair", token}
//   extension -> page  {source: "job-tracker-apply", type: "status", installed: true,
//                       version, connected, paired, signedIn, error?}
//                      {source: "job-tracker-apply", type: "pair",
//                       outcome: "opened" | "refused" | "paired" | "declined", error?}
//
// `token` is a personal access token the page created for this browser.
// `connected` is whether the extension talks to THIS instance and `paired`
// whether it does so with a token; which other instance it talks to is never
// told to a page. `signedIn` is whether the instance accepts the extension:
// true, false, or null when unknown. Pairing opens the extension's own
// confirmation window; nothing is stored without the person's click there
// (background/connection.js). "declined" means the person cancelled or closed
// it, and the page should revoke the token it created. Asking again while a
// request is open replaces it, and the earlier token is never used: a page
// sends one pair request at a time.

export const PAGE_SOURCE = "job-tracker-setup";
export const EXTENSION_SOURCE = "job-tracker-apply";
export const INSTANCE_META = "job-tracker-instance";

type Reply = { ok?: boolean; version?: string; connected?: boolean; paired?: boolean; signedIn?: boolean | null; error?: string };
type Paired = { outcome: "paired" | "declined"; error?: string };

export interface BridgeOptions {
  send: (message: unknown) => Promise<Reply>;
  /** Calls back when the worker says the connection changed, or how a pairing request ended; returns an unsubscribe. */
  onChanged: (callback: (paired?: Paired) => void) => () => void;
  doc?: Document;
  win?: Window;
}

/** Start the bridge on a setup page. Returns a stop function, or null when this is not one. */
export function bridgeSetupPage({ send, onChanged, doc = document, win = window }: BridgeOptions): (() => void) | null {
  const url = doc.querySelector(`meta[name="${INSTANCE_META}"]`)?.getAttribute("content")?.trim();
  if (!url) return null;
  try {
    if (new URL(url).origin !== win.location.origin) return null;
  } catch {
    return null;
  }
  const origin = win.location.origin;
  const post = (data: Record<string, unknown>) => win.postMessage({ source: EXTENSION_SOURCE, ...data }, origin);

  const report = async () => {
    const res = await send({ kind: "instance", action: "status", url });
    post({
      type: "status",
      installed: true,
      version: res.version ?? null,
      connected: res.ok === true && res.connected === true,
      paired: res.ok === true && res.paired === true,
      signedIn: res.ok === true ? res.signedIn ?? null : null,
      ...(res.ok ? {} : { error: res.error || "the extension did not answer" }),
    });
  };

  const onMessage = (event: MessageEvent) => {
    if (event.source !== win || event.origin !== origin) return;
    const data = event.data as { source?: unknown; type?: unknown } | null;
    if (!data || typeof data !== "object" || data.source !== PAGE_SOURCE) return;
    if (data.type === "status") void report();
    else if (data.type === "pair") {
      const token = (data as { token?: unknown }).token;
      void send({ kind: "instance", action: "pair", url, token }).then((res) =>
        post(res.ok ? { type: "pair", outcome: "opened" } : { type: "pair", outcome: "refused", error: res.error || "the extension did not answer" }));
    }
  };
  const onVisible = () => { if (doc.visibilityState === "visible") void report(); };

  win.addEventListener("message", onMessage);
  doc.addEventListener("visibilitychange", onVisible);
  const offChanged = onChanged((paired) => {
    if (paired) post({ type: "pair", ...paired });
    void report();
  });
  void report();
  return () => {
    win.removeEventListener("message", onMessage);
    doc.removeEventListener("visibilitychange", onVisible);
    offChanged();
  };
}
