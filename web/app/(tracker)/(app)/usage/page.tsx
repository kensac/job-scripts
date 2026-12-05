import { redirect } from 'next/navigation'

// Usage is a section of AI & keys, beside the key and model that decide
// it; keep old links working.
export default function UsageRedirect() {
  redirect('/settings#usage')
}
