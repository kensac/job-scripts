/**
 * The path this app is served under, '' at the root of its origin. Next
 * applies it to links, router calls and redirects by itself; a request the
 * browser makes with fetch() or a plain href does not get it, so those
 * build their URL from this.
 *
 * Fixed at build time (WEB_BASE_PATH, read by next.config.mjs), because
 * Next compiles the base path into the client bundle and its routes.
 */
export const BASE_PATH = process.env.NEXT_PUBLIC_BASE_PATH ?? ''
