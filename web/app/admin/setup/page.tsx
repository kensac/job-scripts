'use client'

import { SetupChecklist } from './checklist'

/**
 * The setup checklist. A new instance's first account lands here
 * (app/(auth)/auth/sign-up), and it stays on the rail for later.
 */
export default function SetupPage() {
  return <SetupChecklist />
}
