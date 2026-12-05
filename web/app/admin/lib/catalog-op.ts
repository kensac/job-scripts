import { errorMessage } from './format'
import { BASE_PATH } from '@/lib/base-path'

/**
 * One write against POST /job-scripts/api/catalog, with the API's own
 * refusal surfaced whole. Shared by the presets page and the requests
 * tab, whose two byte-identical local copies threw `new Error(String(
 * res.status))` and reduced every specific refusal to a bare number.
 */
export async function catalogOp(
  body: Record<string, unknown>,
): Promise<unknown> {
  const res = await fetch(`${BASE_PATH}/admin/api/catalog`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify(body),
  })
  if (!res.ok) {
    const d = (await res.json().catch(() => null)) as unknown
    throw Object.assign(
      new Error(
        errorMessage(d) ?? `the API answered ${res.status}; try a refresh`,
      ),
      { status: res.status },
    )
  }
  return res.json()
}
