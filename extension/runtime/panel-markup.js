// Markup the runtime's panel views share. Every view is an HTML string the
// panel surface paints, so text from the page, the API or the person goes
// through escapeHtml before it is interpolated.

import { pairsByHand } from "../background/instance.js";

export const escapeHtml = (value) =>
  String(value ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

/** A step in progress. The heading and detail are markup, escaped by the caller. */
export const workingStatus = (heading, detail) =>
  `<div class="working" role="status"><span class="spinner" aria-hidden="true"></span><div><h4>${heading}</h4><p>${detail}</p></div></div>`;

/** Restarts Autofill after a failed or refused attempt. */
export const TRY_AGAIN_BUTTON = `<button id="jt-autofill" class="primary">Try again</button>`;

/** The footer's resting state; the report panel puts it back on Cancel. */
export const REPORT_BUTTON = `<button id="jt-report-btn">Report an issue</button>`;
// What the panel says before the extension is connected to a Job Tracker.
export const UNCONNECTED_COPY = "Choose Pair on your Job Tracker's Set up the extension page, or open the Job Tracker Apply toolbar popup and pair by hand.";
// What it says when the instance refused the extension's access token.
// A Job Tracker's setup page is linked; the extension's own options page, for
// an API paired directly, cannot be opened from this page, so it is named.
export const reconnectCopy = (reconnect) => `<strong>Job Tracker no longer accepts this extension's access token.</strong> It was revoked or has expired. ${pairsByHand(reconnect)
  ? `${PAIR_BY_HAND_COPY}, then try again.`
  : `<a href="${escapeHtml(reconnect)}" target="_blank" rel="noopener noreferrer">Reconnect on the Set up the extension page</a>, then try again.`}`;
// Where a person pairs again with an API paired directly.
export const PAIR_BY_HAND_COPY = "Open the Job Tracker Apply toolbar popup, choose Change, and pair with a new access token";
