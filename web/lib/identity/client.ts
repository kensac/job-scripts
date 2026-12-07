'use client'

import { BASE_PATH } from '@/lib/base-path'

/**
 * The browser's one client for the API's sign-in routes (/v1/auth/*, the
 * identity contract of #1836). Every page that signs a person in, up or out
 * goes through here, so a change to those routes is a change to this file.
 *
 * The API sets and clears the jt_session cookie itself; these calls reach it
 * through this origin's /api proxy, so the cookie is the site's.
 */

export type SignedInUser = {
  id: number
  email: string
  name: string
  is_admin: boolean
}

export type CurrentSession = {
  user: SignedInUser
  expires_at: string | null
  csrf_token: string | null
}

/** How this instance lets people in (GET /v1/auth/providers). */
export type SignInMethods = {
  /** No account exists yet; the next one made administers the instance. */
  first_run: boolean
  password: {
    /** Password sign-in is offered. Off, an administrator still has it
     *  through `?direct=1`, so a provider outage cannot lock them out.
     *  Absent before single sign-on exists (#1873): on. */
    enabled?: boolean
    /** Anyone may create an account; otherwise it takes an invite. */
    signup_open: boolean
    email_verification: boolean
    password_reset: boolean
  }
  /** The OpenID Connect providers the instance configured. */
  providers?: SsoProvider[]
  /** The one provider the sign-in page goes straight to, when passwords
   *  are off. */
  auto_redirect?: string | null
}

/** `start_path` is relative to the API: /v1/auth/oidc/<id>/start. */
export type SsoProvider = { id: string; name: string; start_path: string }

export type SignupResult =
  | { status: 'signed_in'; session: CurrentSession }
  | { status: 'verify_email'; session: null }

/** A refusal from the API, by its stable code (frontend.md, refusals). */
export class AuthError extends Error {
  constructor(
    readonly code: string,
    message: string,
    readonly status: number,
    /** For a validation failure (code INVALID), the field it is about. */
    readonly field?: string,
  ) {
    super(message)
    this.name = 'AuthError'
  }
}

/** A validation failure, which FastAPI states as a list rather than a
 *  refusal: the first one, named by its field, in the API's words. */
function validationMessage(detail: unknown): string | undefined {
  if (!Array.isArray(detail) || detail.length === 0) return undefined
  const first = detail[0] as { loc?: unknown[]; msg?: string }
  const field = first.loc?.[first.loc.length - 1]
  if (!first.msg) return undefined
  return typeof field === 'string'
    ? `${field.replace(/_/g, ' ')}: ${first.msg.toLowerCase()}`
    : first.msg
}

function invalidField(detail: unknown): string | undefined {
  if (!Array.isArray(detail) || detail.length === 0) return undefined
  const loc = (detail[0] as { loc?: unknown[] }).loc
  const field = loc?.[loc.length - 1]
  return typeof field === 'string' ? field : undefined
}

async function call<T>(method: string, path: string, body?: unknown) {
  let res: Response
  try {
    res = await fetch(`${BASE_PATH}/api/v1/auth${path}`, {
      method,
      headers:
        body === undefined ? undefined : { 'content-type': 'application/json' },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: 'no-store',
      credentials: 'same-origin',
    })
  } catch {
    throw new AuthError('NETWORK', 'could not reach the tracker', 0)
  }
  const payload = (await res.json().catch(() => null)) as {
    detail?: { code?: string; message?: string } | unknown[] | string
  } | null
  if (!res.ok) {
    const detail = payload?.detail
    if (detail && typeof detail === 'object' && !Array.isArray(detail)) {
      throw new AuthError(
        detail.code ?? `HTTP_${res.status}`,
        detail.message ?? `the tracker answered ${res.status}`,
        res.status,
      )
    }
    throw new AuthError(
      res.status === 422 ? 'INVALID' : `HTTP_${res.status}`,
      validationMessage(detail) ??
        (typeof detail === 'string' ? detail : undefined) ??
        `the tracker answered ${res.status}`,
      res.status,
      invalidField(detail),
    )
  }
  return payload as T
}

export const session = () => call<CurrentSession>('GET', '/session')

export const signInMethods = () => call<SignInMethods>('GET', '/providers')

export const signUp = (body: {
  email: string
  password: string
  name?: string
  /** An invitation's token, which admits this address while signups are
   *  closed. */
  invite?: string
}) => call<SignupResult>('POST', '/signup', body)

export const signIn = (body: { email: string; password: string }) =>
  call<CurrentSession>('POST', '/login', body)

export const signOut = () => call<{ ok: boolean }>('POST', '/logout')

export const changePassword = (body: {
  current_password: string
  new_password: string
}) => call<{ ok: boolean }>('POST', '/password', body)

/** The ways this account signs in; only their kinds are read here. */
export const identities = () =>
  call<{ nodes: { kind: string }[] }>('GET', '/identities?first=500')

/** Delete the signed-in account and everything in it. The address is the
 *  typed confirmation; an account with a password also gives it. */
export const deleteAccount = (body: { email: string; password: string }) =>
  call<{ already: boolean; cancelled_tasks: number }>(
    'POST',
    '/account/delete',
    body,
  )

export const requestPasswordReset = (email: string) =>
  call<{ ok: boolean }>('POST', '/password-reset', { email })

export const confirmPasswordReset = (token: string, new_password: string) =>
  call<{ ok: boolean }>('POST', '/password-reset/confirm', {
    token,
    new_password,
  })

export const verifyEmail = (token: string) =>
  call<CurrentSession>('POST', '/verify-email', { token })

/** Where single sign-on with a provider starts: a full navigation, because
 *  the API answers with a redirect to the provider, and comes back to
 *  `next` in this app once the provider has signed the person in. An
 *  invitation's token goes with it, to admit a new account while signups
 *  are closed. */
export function ssoStartUrl(
  provider: SsoProvider,
  next: string,
  invite: string | null,
): string {
  const q = new URLSearchParams({ return_to: next })
  if (invite) q.set('invite', invite)
  return `${BASE_PATH}/api${provider.start_path}?${q}`
}

/**
 * Where to go after signing in: the page that sent the person here, when
 * it is a path on this app. Anything else (another origin, a protocol
 * relative URL) goes to the board, so a crafted link cannot bounce a
 * fresh session somewhere else.
 */
export function safeNext(raw: string | null): string {
  // The browser's URL parser drops tabs and newlines and reads a backslash
  // as a slash, so '/\t/evil.example' and '/\\evil.example' are other
  // sites. Refuse anything a path would not hold, then resolve it and
  // keep it only if it stayed on this origin.
  if (!raw || !raw.startsWith('/') || /[\s\\\u0000-\u001f\u007f]/.test(raw)) {
    return '/'
  }
  const here = 'https://app.invalid'
  let url: URL
  try {
    url = new URL(raw, here)
  } catch {
    return '/'
  }
  if (url.origin !== here) return '/'
  // Resolving dot-segments can leave two slashes in front ('/..//evil.example'
  // resolves to '//evil.example'), which the browser then reads as another
  // host: the path itself must not start like one.
  if (url.pathname.startsWith('//')) return '/'
  return `${url.pathname}${url.search}${url.hash}`
}
