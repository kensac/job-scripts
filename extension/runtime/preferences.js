export function createApplicationPreferences(api) {
  // The panel's preferences: the AI switch, the page-advance switch and the
  // theme, in chrome.storage.local, which every ATS host shares, and in the
  // account. Read before the first paint so the panel never flashes the
  // default.
  //
  // Minimised is the one choice kept per tab, in the page's sessionStorage:
  // a panel minimised on one application to read the form stays minimised
  // through that tab's pages, and a new tab opens it expanded rather than
  // inheriting a choice made for another form.
  const prefs = { collapsed: false, aiAll: false, theme: null, autoAdvance: false };
  const COLLAPSED_KEY = "jt-panel-collapsed";
  const loadPrefs = async () => {
    try {
      const got = await new Promise((r) => chrome.storage.local.get(["aiAll", "theme", "autoAdvance"], r));
      if (got && typeof got.aiAll === "boolean") prefs.aiAll = got.aiAll;
      prefs.theme = got && (got.theme === "light" || got.theme === "dark") ? got.theme : null;
      if (got && typeof got.autoAdvance === "boolean") prefs.autoAdvance = got.autoAdvance;
    } catch (_) {
      // Nothing stored or no storage: the defaults hold.
    }
    try {
      prefs.collapsed = sessionStorage.getItem(COLLAPSED_KEY) === "1";
    } catch (_) {
      // A page that denies storage keeps the panel expanded.
    }
  };
  // The person's copy: user_settings.prefs.apply through the settings
  // endpoints, so the same panel greets them in every browser they sign in
  // to (Kanishk, 2026-09-08). The account's value wins over the browser's
  // cache at start; a change goes to both. Merged on write so the other
  // prefs on the row (auto_draft) keep.
  const PREF_KEYS = ["aiAll", "theme", "autoAdvance"];
  const syncPrefsFromAccount = async () => {
    const res = await api("user/settings", "GET");
    const mine = res.ok && res.json && res.json.prefs && res.json.prefs.apply;
    if (!mine || typeof mine !== "object") return;
    for (const k of PREF_KEYS) if (k in mine) prefs[k] = mine[k];
    try {
      chrome.storage.local.set({ aiAll: prefs.aiAll, theme: prefs.theme, autoAdvance: prefs.autoAdvance });
    } catch (_) {
      // The cache is a convenience; the account has it.
    }
  };
  const savePrefsToAccount = async () => {
    const res = await api("user/settings", "GET");
    if (!res.ok || !res.json) return;
    const all = { ...(res.json.prefs || {}), apply: { ...(res.json.prefs?.apply || {}), aiAll: prefs.aiAll, theme: prefs.theme, autoAdvance: prefs.autoAdvance } };
    await api("user/settings", "PUT", { prefs: all });
  };
  const savePref = (key, value) => {
    if (key === "collapsed") {
      try {
        sessionStorage.setItem(COLLAPSED_KEY, value ? "1" : "0");
      } catch (_) {
        // Holds for this page only.
      }
      return;
    }
    try {
      chrome.storage.local.set({ [key]: value });
    } catch (_) {
      // Nothing to remember it in; it holds for this page.
    }
    savePrefsToAccount();
  };
  return { prefs, savePref, load: async () => { await loadPrefs(); await syncPrefsFromAccount(); } };
}
