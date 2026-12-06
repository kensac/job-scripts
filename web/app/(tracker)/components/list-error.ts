import { ListRequestError } from '@/app/admin/ui/kit'
import { TrackerApiError } from '@/lib/jobs/tracker/types'

/**
 * The tracker client's refusal as the list kit's, so a list reads a
 * refusal's status the same way on both apps: a 404 is an endpoint not
 * deployed yet, anything else is the server's sentence with a retry.
 */
export function asListError(error: unknown): unknown {
  return error instanceof TrackerApiError
    ? new ListRequestError(error.message, error.status)
    : error
}
