import type { Metadata } from 'next'
import { headers } from 'next/headers'
import { BASE_PATH } from '@/lib/base-path'
import {
  INSTANCE_META,
  requestOrigin,
} from '@/lib/jobs/tracker/extension-pairing'
import { ExtensionSetup } from './setup'

/**
 * This Job Tracker's address as the extension stores it: the origin the
 * page was reached at and the app's base path. The extension reaches the API
 * under it at /api/v1 and comes back to this page at /extension.
 */
async function instanceUrl(): Promise<string | null> {
  const origin = requestOrigin(await headers())
  return origin ? `${origin}${BASE_PATH}` : null
}

/**
 * The meta tag is what the extension's bridge looks for: on a page naming
 * its own origin it reports the extension's status and passes on Pair.
 */
export async function generateMetadata(): Promise<Metadata> {
  const instance = await instanceUrl()
  return {
    title: 'Set up the extension',
    ...(instance ? { other: { [INSTANCE_META]: instance } } : {}),
  }
}

export default async function ExtensionSetupPage() {
  return <ExtensionSetup instance={await instanceUrl()} />
}
