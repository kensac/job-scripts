import { redirect } from 'next/navigation'

// Budgets merged into the Users page (cycle-2 IA consolidation); keep old
// links working.
export default function BudgetsRedirect() {
  redirect('/admin/users?tab=budgets')
}
