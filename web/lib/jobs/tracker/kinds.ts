/**
 * Fallback only. The kinds come from `GET /user/message-kinds`; this list is
 * what a filter offers while that request is in flight or if it fails.
 *
 * It is not the source of truth and must not be treated as one. A client-side
 * vocabulary drifts silently: the backend adds a kind, the filter stops
 * offering it, and every page still looks correct.
 */
export const MESSAGE_KINDS_FALLBACK = [
  'rejection',
  'acknowledgement',
  'interview_invite',
  'interview_scheduled',
  'assessment_invite',
  'offer',
  'info_request',
  'recruiter_outreach',
  'position_closed',
  'not_job_related',
] as const
