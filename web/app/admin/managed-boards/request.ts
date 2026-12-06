import type { ManagedBoard, ManagedBoardPatch } from '@/app/admin/lib/api'
import { errorMessage } from '@/app/admin/lib/format'
import { BASE_PATH } from '@/lib/base-path'

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly code?: string,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

export async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, { cache: 'no-store', ...init })
  if (!res.ok) {
    // The board routes answer {error: message, code}; the admin check in
    // front of them answers {error: {code, message}}.
    const body = (await res.json().catch(() => null)) as {
      error?: string | { code?: string }
      code?: string
    } | null
    const code =
      body?.code ??
      (typeof body?.error === 'object' ? body.error.code : undefined)
    throw new ApiError(
      errorMessage(body) ?? `request failed (${res.status})`,
      res.status,
      code,
    )
  }
  if (res.status === 204) return undefined as T
  return res.json() as Promise<T>
}

export function patch(
  id: number,
  body: ManagedBoardPatch,
): Promise<ManagedBoard> {
  return req(`${BASE_PATH}/admin/api/managed-boards/${id}`, {
    method: 'PATCH',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  })
}
