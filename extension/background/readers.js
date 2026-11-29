// A reader the page identified itself (runtime/detect.ts), put in the frame
// that found it. Only a name from the build's detector table is accepted, so
// a message can start one of the extension's own readers and nothing else.
export function createReaderInjector(names, scripting) {
  const allowed = new Set(names);
  return async function injectReader({ name }, sender) {
    const tabId = sender.tab && sender.tab.id;
    if (tabId === undefined || sender.frameId === undefined) return { ok: false, status: 0, error: "no frame" };
    if (!allowed.has(name)) return { ok: false, status: 0, error: "unknown reader" };
    await scripting.executeScript({ target: { tabId, frameIds: [sender.frameId] }, files: [`content-scripts/${name}.js`] });
    return { ok: true };
  };
}
