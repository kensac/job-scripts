import type { Schema } from '@jobtracker/api-client'

/**
 * A board the person may subscribe to. `kind` is the board format (never
 * enumerated client-side); `company` is the employer for a single
 * company's board; `groups` are the active bundles it belongs to; `active`
 * false is a board the catalog has switched off that this person still
 * holds: it renders greyed and can be left but not joined.
 */
export type JobSource = Schema<'Source'>

export type SourceRequest = Schema<'SourceRequest'>

/** `subscribed` is true when every member source is currently enabled. */
export type SourceGroup = Schema<'SourceGroup'>
