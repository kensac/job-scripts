/**
 * The typed client for the Job Tracker API.
 *
 * `schema.ts` is generated from the repository's `openapi.json` by
 * `make schema` and is never edited by hand. Everything here is the one
 * place a caller says where the API is, how it authenticates, and which
 * extra headers every request carries.
 */
import createClient, { type Client, type Middleware } from "openapi-fetch";

import type { components, operations, paths } from "./schema";

export type { components, operations, paths };

/** A named schema from the contract: `Schema<"CurrentSession">`. */
export type Schema<Name extends keyof components["schemas"]> = components["schemas"][Name];

/** A value, or a function that produces it for each request. */
type PerRequest<T> = T | (() => T | Promise<T>);

/**
 * How a request proves who sends it.
 *
 * - `cookie`: the browser attaches the `jt_session` cookie. For a page served
 *   from the instance, or a client the API's CORS policy lets send
 *   credentials. A cookie write from another origin also needs the session's
 *   CSRF token in `X-CSRF-Token`, which goes in `headers`.
 * - `bearer`: `Authorization: Bearer <token>`, a personal access token, and
 *   never the browser's cookies. A function is read on every request, so a
 *   token replaced in storage takes effect on the next call.
 * - `none`: neither, for unauthenticated routes such as `GET /v1/version`.
 */
export type Credentials =
  | { kind: "cookie" }
  | { kind: "bearer"; token: PerRequest<string> }
  | { kind: "none" };

export interface ClientOptions {
  /**
   * Where the contract's paths are served from, without a trailing slash:
   * the paths themselves start with `/v1`. `/api` for a page served by the
   * web app, which proxies `/api/*` to the API; an instance's origin plus
   * `/api` for the extension; the API's own origin when calling it directly.
   */
  baseUrl: string;
  /** Defaults to `cookie`. */
  credentials?: Credentials;
  /**
   * Headers every request carries, such as an access proxy's service
   * headers. `Authorization` is the client's own and is refused here.
   */
  headers?: PerRequest<Record<string, string>>;
  /** The fetch to call. Defaults to the global one, read at call time. */
  fetch?: typeof globalThis.fetch;
}

export type ApiClient = Client<paths>;

async function resolve<T>(value: PerRequest<T>): Promise<T> {
  return typeof value === "function" ? await (value as () => T | Promise<T>)() : value;
}

/** Fails when the headers name `Authorization`, which `credentials` owns. */
function checkHeaders(headers: Record<string, string>): Record<string, string> {
  if (Object.keys(headers).some((name) => name.toLowerCase() === "authorization")) {
    throw new Error("Authorization is set by `credentials`, not by `headers`.");
  }
  return headers;
}

export function createApiClient(options: ClientOptions): ApiClient {
  const credentials = options.credentials ?? { kind: "cookie" };
  const { headers } = options;
  if (headers !== undefined && typeof headers !== "function") checkHeaders(headers);
  // A bearer request must not carry the browser's session as well: the API
  // would accept either, and which one acted would depend on the browser's
  // cookie jar rather than on the caller.
  const mode: RequestCredentials = credentials.kind === "cookie" ? "include" : "omit";
  const client = createClient<paths>({
    baseUrl: options.baseUrl.replace(/\/+$/, ""),
    credentials: mode,
    // Read at call time so a test or a runtime that replaces the global
    // after the client is built is still the one called.
    fetch: (request) => (options.fetch ?? globalThis.fetch)(request),
  });

  const perRequest: Middleware = {
    async onRequest({ request }) {
      // `credentials` decides who a request is, for every call: a call's own
      // `Authorization` or `credentials` would let one call act as someone
      // else, so the first is refused and the second overridden.
      if (request.headers.has("Authorization")) {
        throw new Error("Authorization is set by `credentials`, not by a call's headers.");
      }
      if (headers !== undefined) {
        for (const [name, value] of Object.entries(checkHeaders(await resolve(headers)))) {
          // A call's own header is the more specific one and wins.
          if (!request.headers.has(name)) request.headers.set(name, value);
        }
      }
      if (credentials.kind === "bearer") {
        request.headers.set("Authorization", `Bearer ${await resolve(credentials.token)}`);
      }
      return request.credentials === mode ? request : new Request(request, { credentials: mode });
    },
  };
  client.use(perRequest);
  return client;
}
