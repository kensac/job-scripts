/**
 * Rows a ledger adds each time it reaches its end: how many `useListWindow`
 * renders per step, and how many a table paged by the API asks for, so a
 * paged table scrolls exactly like one held in the browser. Plain module
 * (not the client kit) so route handlers can read it too.
 */
export const LEDGER_STEP = 200
