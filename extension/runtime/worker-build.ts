// Whether the background worker is the one this build shipped.
//
// Chrome can keep running a service worker registered by an older build
// after the extension's files change: a browser restart reads the new
// content scripts from disk but leaves the registered worker alone until the
// extension is reloaded. The content scripts then speak to a worker that
// does not know their messages. A reader found by its page (runtime/detect.ts)
// asks the worker to inject it, an older worker takes the request for an
// API call, and the panel never appears.
//
// Every bundle of one build carries the same BUILD string, so a content
// script can ask the worker for its own and compare. A content script cannot
// reload the extension; an extension page can. So on a mismatch the content
// script loads worker-check.html in a hidden frame, which asks again and
// reloads the extension once per build. The worker that starts after the
// reload puts the detector back in the tab that asked, so that page gets its
// reader without being reloaded.

declare const __JT_BUILD__: string;

/** This build's id: the same in the worker, every content script and every page. */
export const BUILD: string = typeof __JT_BUILD__ === "string" ? __JT_BUILD__ : "unbuilt";

export const RELOAD_KEY = "workerReload";
export const CHECK_PAGE = "worker-check.html";
// A resume older than this belongs to a reload that never happened in time.
const RESUME_MS = 60_000;

type Send = (message: unknown) => Promise<unknown>;

type BuildReply = { build?: unknown; stale?: unknown } | null;
const askBuild = async (send: Send) => (await send({ kind: "build" }).catch(() => null)) as BuildReply;

/** True when the worker answered with this build's id. */
export async function workerIsCurrent(send: Send, build = BUILD): Promise<boolean> {
  return (await askBuild(send))?.build === build;
}

/**
 * From a content script: if the worker is not this build's, load the check
 * page in a hidden frame. `resume` is the page to give its reader back after
 * the reload. Returns whether the check page was loaded.
 */
export async function checkWorker(
  send: Send,
  { resume = location.href, doc = document, pageUrl = (path: string) => chrome.runtime.getURL(path), build = BUILD } = {},
): Promise<boolean> {
  const reply = await askBuild(send);
  // No answer at all is this content script's own extension gone (reloaded
  // under the page, runtime/worker.ts STALE): there is nothing to load the
  // check page from, and the page needs reloading, not the extension.
  if (!reply || reply.stale || reply.build === build) return false;
  const frame = doc.createElement("iframe");
  frame.src = `${pageUrl(CHECK_PAGE)}?resume=${encodeURIComponent(resume)}`;
  frame.setAttribute("aria-hidden", "true");
  frame.tabIndex = -1;
  frame.style.cssText = "display:none!important";
  (doc.body || doc.documentElement).appendChild(frame);
  return true;
}

type Storage = Pick<chrome.storage.StorageArea, "get" | "set">;
type Recorded = { build?: unknown; at?: unknown; resume?: unknown };

/**
 * From worker-check.html: reload the extension when its worker is not this
 * build's, at most once per build, so a worker that stays old after a reload
 * cannot send every page into a loop of reloads.
 */
export async function recoverWorker({
  send, storage, reload, resume, build = BUILD, now = Date.now,
}: { send: Send; storage: Storage; reload: () => void; resume: string | null; build?: string; now?: () => number }): Promise<"current" | "tried" | "reloading"> {
  if (await workerIsCurrent(send, build)) return "current";
  const recorded = (await storage.get(RELOAD_KEY))[RELOAD_KEY] as Recorded | undefined;
  if (recorded?.build === build) return "tried";
  await storage.set({ [RELOAD_KEY]: { build, at: now(), resume: resume && /^https:\/\//.test(resume) ? resume : null } });
  reload();
  return "reloading";
}

/**
 * From the worker at startup: the page that asked for the reload gets the
 * detector back, which finds its reader again. Consumed once, and only by
 * the build the reload was for. Returns the tab ids it went to.
 */
export async function resumeAfterReload({
  storage, findTabs, inject, build = BUILD, now = Date.now,
}: { storage: Storage; findTabs: (url: string) => Promise<number[]>; inject: (tabId: number) => Promise<unknown>; build?: string; now?: () => number }): Promise<number[]> {
  const recorded = (await storage.get(RELOAD_KEY))[RELOAD_KEY] as Recorded | undefined;
  if (!recorded || recorded.build !== build || typeof recorded.resume !== "string") return [];
  // Keep the build so the guard holds; drop the page so it is resumed once.
  await storage.set({ [RELOAD_KEY]: { ...recorded, resume: null } });
  if (typeof recorded.at !== "number" || now() - recorded.at > RESUME_MS) return [];
  const tabs = await findTabs(recorded.resume);
  await Promise.all(tabs.map((tabId) => inject(tabId).catch(() => undefined)));
  return tabs;
}
