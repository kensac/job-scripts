import { SubmissionStore } from "./submissions.js";
import { PolicyStore, TableStore } from "./policy.js";
import { ReportUploadQueue } from "./report-uploads.js";
import { ApplyQueue } from "./queue.js";
import { createReaderInjector } from "./readers.js";
import { InstanceStore } from "./instance.js";
import { UNCONNECTED, call, callRecorded, fetchPdf, isApiCall, publicRoute } from "./api.js";
import { createConnection } from "./connection.js";
import detectors from "../adapters/detectors.generated.json";
import { BUILD, resumeAfterReload } from "../runtime/worker-build";

// preset: the instance URL this build was made for, or "" (JT_INSTANCE_URL).
export function startBackground(adapterNames, preset) {

const instances = new InstanceStore(chrome.storage.local, preset);
const current = () => instances.current();
const currentUrl = async () => (await current())?.url ?? null;
const callInstance = async (msg, url) => callRecorded(msg, url, await current());

async function pdf({ path }) {
  const conn = await current();
  return conn ? fetchPdf(path, conn) : UNCONNECTED;
}

// A public form API a reader needs that the page's own content security
// policy will not let a content script reach (Greenhouse's boards API).
// Allowlisted by host; the reader gets the JSON body.
const PUBLIC = ["boards-api.greenhouse.io"];
async function get({ url }) {
  const u = new URL(url);
  if (!PUBLIC.includes(u.hostname)) return { ok: false, status: 0, error: "host not allowed" };
  const res = await fetch(url);
  return { ok: res.ok, status: res.status, json: res.ok ? await res.json() : null };
}


const submissions = new SubmissionStore(chrome.storage.session, callInstance, currentUrl);
const reportUploads = new ReportUploadQueue(chrome.storage.local, (path, method, body, url) => callInstance({ path, method, body }, url), currentUrl);
const wakeReportUploads = async () => {
  void reportUploads.pump();
  return { ok: true };
};
chrome.alarms.create("report-uploads", { periodInMinutes: 1 });
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "report-uploads") void reportUploads.pump();
});
void reportUploads.pump();
// The server's feature switches, from the instance's public route (the API
// answers it alike for everyone): the content script names an adapter and
// gets back a validated configuration or unavailable. See policy.js.
const routeOf = (name) => async () => {
  const conn = await current();
  return conn ? publicRoute(conn, name) : null;
};
const policy = new PolicyStore(chrome.storage.local, fetch, routeOf("config"));
// The published form table for a system, decoded, checked against its
// digest and against the table format; 404 means the bundled table applies.
// See policy.js.
const tables = new TableStore(chrome.storage.local, fetch, routeOf("table"));
const injectReader = createReaderInjector(detectors.map((d) => d.name), chrome.scripting);
// A page whose content script found this worker out of date reloaded the
// extension (runtime/worker-build.ts). Its detector went with the reload;
// put it back so the page finds its reader without being reloaded.
void resumeAfterReload({
  storage: chrome.storage.local,
  // Every tab, compared exactly: a url is not a match pattern.
  findTabs: async (url) => (await chrome.tabs.query({})).filter((tab) => tab.url === url && tab.id !== undefined).map((tab) => tab.id),
  inject: (tabId) => chrome.scripting.executeScript({ target: { tabId, frameIds: [0] }, files: ["content-scripts/reader-detector.js"] }),
}).catch(() => undefined);
chrome.tabs.onRemoved.addListener(async (tabId) => {
  const all = await chrome.storage.session.get(null);
  const keys = Object.keys(all).filter((key) => key.startsWith(`submission:${tabId}:`) || key === `panel:${tabId}`);
  if (keys.length) await chrome.storage.session.remove(keys);
});

// THE PANEL IN THE TOP FRAME.
//
// When the form is embedded in a cross-origin iframe, runtime/application.js
// runs beside the form and the panel goes in the top frame (README, "Where
// the panel sits"). Two content scripts in one tab cannot speak to each
// other, so every operation and every event passes through here.
//
// The owner is kept in session storage rather than a variable: this worker is
// stopped whenever the browser feels like it, and a click that came back to
// no owner would be a button that silently did nothing.
const ownerKey = (tabId) => `panel:${tabId}`;

async function panelOp({ op, args }, sender) {
  const tabId = sender.tab && sender.tab.id;
  if (tabId === undefined) return { ok: false, status: 0, error: "no tab" };
  const deliver = () => chrome.tabs.sendMessage(tabId, { kind: "panel-op", op, args }, { frameId: 0 });
  if (op === "remove") await chrome.storage.session.remove(ownerKey(tabId));
  else await chrome.storage.session.set({ [ownerKey(tabId)]: sender.frameId });
  try {
    await deliver();
  } catch (_) {
    // Nothing is listening in the top frame yet, or the page navigated out
    // from under the last injection. Put panel.js there and deliver again;
    // the file guards itself against being run twice.
    await chrome.scripting.executeScript({ target: { tabId, frameIds: [0] }, files: ["panel.js"] });
    await deliver();
  }
  return { ok: true };
}

// A control the person used, back to the frame that painted it.
async function panelEvent({ event }, sender) {
  const tabId = sender.tab && sender.tab.id;
  if (tabId === undefined) return { ok: false, status: 0, error: "no tab" };
  const got = await chrome.storage.session.get(ownerKey(tabId));
  const frameId = got[ownerKey(tabId)];
  if (frameId === undefined) return { ok: false, status: 0, error: "no panel owner" };
  await chrome.tabs.sendMessage(tabId, { kind: "panel-event", event }, { frameId });
  return { ok: true };
}

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  (msg.kind === "panel" ? panelOp(msg, sender)
    : msg.kind === "queue" ? queue.handle(msg, sender)
    : msg.kind === "tab" ? tabAction(msg)
    : msg.kind === "panel-event" ? panelEvent(msg, sender)
    : msg.kind === "submission" ? submissions.handle(msg, sender)
    : msg.kind === "report-pump" ? wakeReportUploads()
    : msg.kind === "policy" ? policy.resolve(msg.adapter)
    : msg.kind === "table" ? tables.resolve(msg.system)
    : msg.kind === "reader-detected" ? injectReader(msg, sender)
    : msg.kind === "instance" ? connection.handle(msg, sender)
    : msg.kind === "pdf" ? pdf(msg)
    : msg.kind === "get" ? get(msg)
    : msg.kind === "build" ? Promise.resolve({ ok: true, build: BUILD })
    : isApiCall(msg) ? current().then((conn) => call(msg, conn))
    : Promise.resolve({ ok: false, status: 0, error: `unknown message: ${String(msg.kind)}` }))
    .then(reply)
    .catch((e) => reply({ ok: false, status: 0, error: String(e) }));
  return true;
});

// The popup and the keyboard commands reach the application flow in a tab
// through here: the flow answers in whichever frame holds the form, and a
// frame without a reader never answers. No answer is a page Job Tracker does
// not fill, not an error.
async function tabAction({ tabId, action }) {
  if (!Number.isInteger(tabId)) return { ok: false, error: "no tab" };
  try {
    const res = await chrome.tabs.sendMessage(tabId, { kind: "tab", action });
    return res || { ok: false, absent: true };
  } catch (_) {
    return { ok: false, absent: true };
  }
}

const queue = new ApplyQueue(chrome.storage.session, async (msg) => call(msg, await current()), adapterNames, chrome.tabs);

const connection = createConnection({
  instances,
  call,
  session: chrome.storage.session,
  permissions: chrome.permissions,
  scripting: chrome.scripting,
  tabs: chrome.tabs,
  windows: chrome.windows,
  extensionUrl: chrome.runtime.getURL(""),
  version: chrome.runtime.getManifest().version_name || chrome.runtime.getManifest().version,
  newId: () => crypto.randomUUID(),
  now: () => Date.now(),
  // Reports captured for the old instance stay addressed to it, and what was
  // opened from the old instance's queue is not this one's.
  beforeSwitch: (previous) => reportUploads.claim(previous?.url ?? null),
  afterSwitch: () => queue.restart(),
});
chrome.windows.onRemoved.addListener((windowId) => { void connection.windowClosed(windowId); });

chrome.commands.onCommand.addListener(async (command, tab) => {
  const active = tab || (await chrome.tabs.query({ active: true, currentWindow: true }))[0];
  if (!active) return;
  if (command === "open-next-job") await queue.next({ tabId: active.id, tabUrl: active.url });
  else if (command === "autofill-page") await tabAction({ tabId: active.id, action: "autofill" });
});

}
