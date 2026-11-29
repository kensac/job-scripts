import { escapeHtml, REPORT_BUTTON } from "./panel-markup.js";

export function createPanelShell({ prefs, surface, operation, getPanelUp, getSubmission, getApplicationContext }) {
  const THEME_NEXT = { light: "dark", dark: null, null: "light" };
  // Which build is loaded, so a stale one is visible at a glance.
  const buildLabel = (() => { try { const m = chrome.runtime.getManifest(); return m.version_name || m.version; } catch (_) { return ""; } })();
  const themeLabel = (t) => (t === "light" ? "Light" : t === "dark" ? "Dark" : "System");
  const themeIcon = (t) => (t === "light" ? "☀" : t === "dark" ? "☾" : "◐");
  const themeTitle = (t) => `Theme: ${themeLabel(t)}. Switch to ${themeLabel(THEME_NEXT[String(t)])}`;
  const render = (html) => {
    if (!getPanelUp()) return;
    surface.paint(`
      <div class="head">
        <div class="brand" data-jt-drag><button id="jt-drag" class="drag-handle" data-jt-drag aria-label="Move panel" title="Drag to move. Arrow keys move it; Shift moves it farther."><span aria-hidden="true">⠿</span></button><span class="brand-mark" aria-hidden="true">↗</span><div><h3>Job Tracker</h3><span class="eyebrow">Apply assistant</span></div></div>
        <div class="head-actions"><button id="jt-theme" aria-label="${escapeHtml(themeTitle(prefs.theme))}" title="${escapeHtml(themeTitle(prefs.theme))}">${themeIcon(prefs.theme)}</button>
        <button id="jt-min" aria-label="${prefs.collapsed ? "Expand panel" : "Minimise panel"}" aria-expanded="${!prefs.collapsed}" title="${prefs.collapsed ? "Expand" : "Minimise"}">${prefs.collapsed ? "+" : "−"}</button></div>
        <div id="jt-operation" role="status">${operationControls()}</div>
      </div>
      <div class="body">
        <div class="application-context"><span class="eyebrow">Current application</span><div class="application-title">${escapeHtml(getApplicationContext().matchedTitle() || getSubmission()?.title || document.title || "Application form")}</div><span class="muted">${escapeHtml(location.hostname)}${getApplicationContext().current ? (getApplicationContext().current.job ? " · on your board" : " · not on your board") : ""}</span>${getApplicationContext().postingFacts()}</div>
        ${getApplicationContext().previousApplicationNotice()}
        <div class="workspace">${html}</div>
        <details class="settings"><summary>Autofill preferences</summary>
          <label class="switch"><span><span class="setting-title">Draft unanswered text</span><span class="setting-description">Use AI for free-text questions too. Review before submitting.</span></span><input type="checkbox" role="switch" id="jt-ai-all" ${prefs.aiAll ? "checked" : ""}></label>
          <label class="switch"><span><span class="setting-title">Continue between pages</span><span class="setting-description">Advance after filling. Always stop before Submit.</span></span><input type="checkbox" role="switch" id="jt-advance" ${prefs.autoAdvance ? "checked" : ""}></label>
        </details>
        <div class="panel-footer"><div id="jt-report">${REPORT_BUTTON}</div><button id="jt-reset-pos" class="quiet">Reset panel position</button><span class="muted build-label" title="Extension build">${escapeHtml(buildLabel)}</span></div>
      </div>`, { theme: prefs.theme, collapsed: prefs.collapsed });
  };

  function operationControls() {
    if (!operation.busy) return "";
    if (operation.state === "stopped") return `<p>Stopping autofill…</p>`;
    const paused = operation.state === "paused";
    return `<div class="operation-controls${paused ? " paused" : ""}"><span>${paused ? "Autofill paused" : "Autofill is running"}</span><button id="jt-pause" class="${paused ? "accent" : ""}" aria-label="${paused ? "Resume autofill" : "Pause autofill"}">${paused ? "Resume" : "Pause"}</button><button id="jt-stop" aria-label="Stop autofill">Stop</button></div>`;
  }
  return { THEME_NEXT, themeIcon, themeTitle, render, operationControls };
}
