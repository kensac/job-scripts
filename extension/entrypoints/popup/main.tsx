import { ADAPTER_LABELS } from "../../adapters/registry";
import { mountPopup, type PopupBridge } from "../../ui/popup";

const bridge: PopupBridge = {
  send: (msg) => chrome.runtime.sendMessage(msg).then((res) => res ?? { ok: false }, () => ({ ok: false })),
  activeTab: async () => (await chrome.tabs.query({ active: true, currentWindow: true }))[0] ?? null,
  shortcuts: async () => (await chrome.commands.getAll()).map((c) => ({ name: c.name || "", shortcut: c.shortcut || "" })),
  openTab: (url) => { void chrome.tabs.create({ url }); window.close(); },
  openOptions: () => { void chrome.runtime.openOptionsPage(); window.close(); },
  close: () => window.close(),
  theme: async () => {
    const { theme } = await chrome.storage.local.get("theme");
    return theme === "light" || theme === "dark" ? theme : null;
  },
};

mountPopup(document.getElementById("root")!, bridge, ADAPTER_LABELS);
