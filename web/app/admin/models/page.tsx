'use client'

import { PageHeader } from '../ui/kit'
import { TaskModelsView } from '../components/task-models-view'

/**
 * A page of its own rather than a tab on AI spend: this changes what the
 * fleet runs, and the rule that data reads as data and actions read as
 * actions applies here as much as on a page. Spend is read together with
 * it, so the two are sibling pages under the one AI spend rail entry.
 */
export default function ModelsPage() {
  return (
    <div>
      <PageHeader
        title="Models"
        description="Which model runs each AI task. Choosing outside what a call site sanctioned is allowed, and is recorded as an override."
      />
      <TaskModelsView />
    </div>
  )
}
