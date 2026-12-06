// Reloads the extension when its background worker is not this build's
// (runtime/worker-build.ts): an extension page can, a content script cannot.
// A content script loads it in a hidden frame. Opened as a tab (an install
// script refreshing the worker after replacing the extension's files), it
// closes its tab when there is nothing to do; a reload closes it anyway.
import { recoverWorker } from "../../runtime/worker-build";

const outcome = await recoverWorker({
  send: (message) => chrome.runtime.sendMessage(message),
  storage: chrome.storage.local,
  reload: () => chrome.runtime.reload(),
  resume: new URLSearchParams(location.search).get("resume"),
});
document.body.dataset.outcome = outcome;
if (window.top === window) {
  const tab = await chrome.tabs.getCurrent();
  if (tab?.id !== undefined) await chrome.tabs.remove(tab.id);
}
