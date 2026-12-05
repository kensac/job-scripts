import { mountOptions, type OptionsBridge } from "../../ui/options";

const query = new URLSearchParams(location.search);

const bridge: OptionsBridge = {
  params: { pairing: query.get("pairing") },
  send: async (message) => (await chrome.runtime.sendMessage({ kind: "instance", ...message }).catch(() => null)) ?? { ok: false, error: "The extension did not answer. Reload it at chrome://extensions." },
  requestPermission: (pattern) => chrome.permissions.request({ origins: [pattern] }).catch(() => false),
  openTab: (url) => { void chrome.tabs.create({ url }); },
  close: () => window.close(),
  theme: async () => {
    const { theme } = await chrome.storage.local.get("theme");
    return theme === "light" || theme === "dark" ? theme : null;
  },
};

mountOptions(document.getElementById("root")!, bridge);
