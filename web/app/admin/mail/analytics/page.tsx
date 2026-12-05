'use client'

import { PageHeader } from '../../ui/kit'
import { MailAnalyticsView } from '../../components/mail-analytics'
import { ReviewRatesView } from '../../components/review-rates'

/**
 * A sibling page of the mail list (the Mail rail entry's sub-nav) rather
 * than an in-page tab: that page spends its TabRow on All/Unmatched/Matched.
 *
 * The two surfaces answer different questions. The list answers "why did THIS
 * message get that answer" and has to show the message to do it. This answers
 * "where is the pipeline wrong", which is a GROUP BY rather than a hundred
 * messages read by hand.
 */
export default function MailAnalyticsPage() {
  return (
    <div>
      <PageHeader
        title="Mail analytics"
        description="Where the mail pipeline is wrong, as distributions rather than examples."
      />
      <MailAnalyticsView />
      {/* The same question one step further on. The distributions above say
          where the pipeline is wrong by its own account; this says whether
          anyone has ever checked, which until now nobody could ask. It sits
          here rather than on its own page because one table of five tiers
          does not justify a route of its own. */}
      <ReviewRatesView />
    </div>
  )
}
