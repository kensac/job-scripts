import type { ManagedBoard, ManagedBoardPatch } from '@/app/admin/lib/api'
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
    const body = (await res.json().catch(() => null)) as {
      error?: string
      code?: string
    } | null
    throw new ApiError(
      body?.error ?? `request failed (${res.status})`,
      res.status,
      body?.code,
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
