import { JobsGrid } from '../components/jobs-grid'
import { OnboardingChecklist } from '../components/onboarding-checklist'

export default function JobTrackerPage() {
  return (
    <>
      {/* The board has no visible title (every pixel goes to the grid),
          but the page still needs its one h1 for heading navigation. */}
      <h1 className="sr-only">Board</h1>
      {/* Floats over the board (fixed), so the board keeps its exact
          viewport-height layout whether or not the checklist arrives. */}
      <OnboardingChecklist />
      <JobsGrid />
    </>
  )
}
