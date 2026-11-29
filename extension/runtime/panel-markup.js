// Markup the runtime's panel views share. Every view is an HTML string the
// panel surface paints, so text from the page, the API or the person goes
// through escapeHtml before it is interpolated.

export const escapeHtml = (value) =>
  String(value ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

/** A step in progress. The heading and detail are markup, escaped by the caller. */
export const workingStatus = (heading, detail) =>
  `<div class="working" role="status"><span class="spinner" aria-hidden="true"></span><div><h4>${heading}</h4><p>${detail}</p></div></div>`;

/** Restarts Autofill after a failed or refused attempt. */
export const TRY_AGAIN_BUTTON = `<button id="jt-autofill" class="primary">Try again</button>`;

/** The footer's resting state; the report panel puts it back on Cancel. */
export const REPORT_BUTTON = `<button id="jt-report-btn">Report an issue</button>`;
