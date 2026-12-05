import { NextResponse, type NextRequest } from 'next/server'

/**
 * RFC 8058 one-click unsubscribe: a mail client POSTs to the emailed page
 * URL, and a page cannot read a request body, so that POST is rewritten to
 * the API's unsubscribe route through the same-origin proxy. The page's
 * own confirm button is a server action, whose POST carries Next-Action
 * and must reach the page untouched. A rewrite, not a redirect: one-click
 * clients are not obliged to follow a redirect with their POST.
 *
 * Nothing else passes through here. Who may see what is the API's to
 * decide, on every request, from the session cookie.
 */
export function proxy(req: NextRequest) {
  if (req.method === 'POST' && !req.headers.get('next-action')) {
    const url = req.nextUrl.clone()
    url.pathname = '/api/v1/digest/unsubscribe'
    return NextResponse.rewrite(url)
  }
  return NextResponse.next()
}

export const config = { matcher: ['/unsubscribe'] }
