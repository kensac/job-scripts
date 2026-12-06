import { redirect } from 'next/navigation'

// Source requests merged into the Sources page (cycle-2 IA consolidation);
// keep old links working.
export default function RequestsRedirect() {
  redirect('/admin/sources?tab=requests')
}
