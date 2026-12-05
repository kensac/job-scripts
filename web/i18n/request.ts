import { getRequestConfig } from 'next-intl/server'

/**
 * The app's one locale until a second catalog exists. Strings live in
 * messages/<locale>.json; their keys are typed from the English catalog
 * (global.d.ts), so a key that is not in it fails the typecheck.
 */
export const LOCALE = 'en'

export default getRequestConfig(async () => ({
  locale: LOCALE,
  messages: (await import(`../messages/${LOCALE}.json`)).default,
}))
