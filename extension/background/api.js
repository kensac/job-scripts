import { apiRoot, extensionRoute, refusal, requestInit } from "./instance.js";

// Every request the extension makes to a Job Tracker's API is built here:
// the authenticated calls (call, callRecorded, fetchPdf) and where the public
// feature switches and form tables are read (publicRoute, fetched and
// verified by policy.js). Nothing else in the extension names an API path's
// root or sets a request's credentials, so moving to a generated API client,
// or checking the instance's version, is a change to this module.

// What every call answers before the person has paired the extension with a
// Job Tracker (and the build presets none): nothing is sent anywhere.
export const UNCONNECTED = { ok: false, status: 0, unconnected: true, error: "not connected to a Job Tracker" };

// Every API call goes through here, from the service worker, which holds
// host permission on the instance and its access token (see instance.js);
// a content script on the ATS page could do neither. The content script
// sends {path, method, body} and gets back {ok, status, json}, or
// {ok: false, reconnect} when the instance refused the token (revoked or
// expired), or {ok: false, signin} when a preset install's session ended.
// `conn` is the connection; a caller that recorded work against one
// instance passes that one.
//
// A message is an API call only when it names a path and no kind. Any other
// message the worker does not route is from a content script of another
// build, and must not reach the instance as a request for "undefined".
export const isApiCall = (msg) => !!msg && msg.kind === undefined && typeof msg.path === "string";

export async function call({ path, method = "GET", body = undefined }, conn) {
  if (!conn) return UNCONNECTED;
  const binary = body instanceof Uint8Array;
  const res = await fetch(apiRoot(conn.url) + path, requestInit(conn, {
    method,
    headers: body ? { "content-type": binary ? "application/octet-stream" : "application/json" } : {},
    body: binary ? body : body ? JSON.stringify(body) : undefined,
    redirect: "manual",
  }));
  // A refused token or ended session answers 401; a deployment's sign-in
  // middleware may redirect instead. Anything else that is not JSON is an
  // outage in front of the API or an unhandled API error, never a reason to
  // reconnect.
  if (res.type === "opaqueredirect" || res.status === 401) {
    return { ok: false, status: res.status || 401, ...refusal(conn) };
  }
  const type = res.headers.get("content-type") || "";
  if (!type.includes("json")) return { ok: false, status: res.status, error: `not JSON (${type || "no content type"})` };
  return { ok: res.ok, status: res.status, json: await res.json() };
}

// Work recorded against one instance (a page report, a submission attempt)
// keeps only that instance's URL and goes to it with the connection `conn`
// the extension has now, so a re-pair's new token is used, and never to
// another instance; the token itself is never copied into the record. Work
// recorded while nothing was connected goes to whatever is connected now.
export function callRecorded(msg, url, conn) {
  if (!url || conn?.url === url) return call(msg, conn);
  return Promise.resolve({ ok: false, status: 0, ...refusal({ url, token: true }) });
}

/** A resume PDF, as bytes the content script can turn back into a File. */
export async function fetchPdf(path, conn) {
  const res = await fetch(apiRoot(conn.url) + path, requestInit(conn, { redirect: "manual" }));
  if (!res.ok || !(res.headers.get("content-type") || "").includes("pdf")) {
    return { ok: false, status: res.status };
  }
  const name = /filename="([^"]+)"/.exec(res.headers.get("content-disposition") || "");
  return {
    ok: true,
    name: name ? name[1] : "resume.pdf",
    bytes: Array.from(new Uint8Array(await res.arrayBuffer())),
  };
}

/** Where a public extension route (config, recipe) is read, and how. policy.js fetches it. */
export const publicRoute = (conn, name) => ({ url: extensionRoute(conn.url, name), init: requestInit(conn) });
