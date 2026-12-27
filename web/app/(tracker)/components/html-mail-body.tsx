'use client'

import { useEffect, useMemo, useState } from 'react'
import { Btn, EmptyText } from '@/app/admin/ui/kit'

type MailMode = 'rendered' | 'text'
const MODE_KEY = 'rampx-mail-mode'

function readMode(): MailMode {
  try {
    return localStorage.getItem(MODE_KEY) === 'text' ? 'text' : 'rendered'
  } catch {
    return 'rendered'
  }
}

// Imports cut body_text at this many characters until 2026-10-10 (#956);
// bodies are stored whole since. The cut was a Python slice, which counts
// code points, so a text of exactly this many was cut there and a longer
// one is whole.
const IMPORT_CUT_CHARS = 20_000

function cutAtImport(text: string | null | undefined): boolean {
  return (
    !!text &&
    text.length >= IMPORT_CUT_CHARS &&
    [...text].length === IMPORT_CUT_CHARS
  )
}

/**
 * The one way a message body renders, everywhere a body renders (the
 * reader, the thread, the decision drawer): the sanitised document by
 * default, with a switch to the plain text that is remembered across
 * messages. A thread that rendered text beside a reader that rendered
 * markup was the inconsistency the maintainer named; a body with no markup
 * renders its text and offers no switch.
 */
export function MailBody({
  html,
  text,
  blockedCount = 0,
  compact,
}: {
  html: string | null | undefined
  text: string | null | undefined
  blockedCount?: number
  /** Inside a timeline entry: a shorter frame. */
  compact?: boolean
}) {
  const [mode, setMode] = useState<MailMode>('rendered')
  useEffect(() => setMode(readMode()), [])
  const choose = (next: MailMode) => {
    setMode(next)
    try {
      localStorage.setItem(MODE_KEY, next)
    } catch {
      // Private mode or blocked storage: the choice still applies here.
    }
  }
  const hasHtml = Boolean(html)
  const hasText = Boolean(text)
  if (!hasHtml && !hasText) {
    return (
      <EmptyText>
        This message has no body stored, so there is nothing to read here even
        though the message exists.
      </EmptyText>
    )
  }
  const showText = !hasHtml || (mode === 'text' && hasText)
  return (
    <div className="space-y-2">
      {hasHtml && hasText && (
        <div className="flex items-center gap-1.5">
          <Btn
            size="sm"
            variant={showText ? 'outline' : 'primary'}
            onClick={() => choose('rendered')}
          >
            Rendered
          </Btn>
          <Btn
            size="sm"
            variant={showText ? 'primary' : 'outline'}
            onClick={() => choose('text')}
          >
            Text only
          </Btn>
        </div>
      )}
      {showText ? (
        <div className="text-sm leading-relaxed whitespace-pre-wrap text-[var(--x-ink)]">
          {text}
        </div>
      ) : (
        <HtmlMailBody
          html={html as string}
          blockedCount={blockedCount}
          compact={compact}
        />
      )}
      {/* A note, so a partial document reads as history rather than a
          rendering bug. */}
      {cutAtImport(text) && (
        <p className="text-[11px] text-[var(--x-ash)]">
          This message was truncated when it was imported; the original was
          longer than what is stored here.
        </p>
      )}
    </div>
  )
}

/**
 * A sanitised mail document, rendered as the untrusted thing it is.
 *
 * Defense has two layers ON PURPOSE and neither is sufficient alone: the
 * server's nh3 allowlist already stripped scripts, styles, handlers and
 * javascript: URLs, and this component still renders only inside a
 * sandboxed iframe (no allow-scripts, no allow-same-origin) with a CSP
 * that blocks every fetch by default. Never move this markup into the
 * app's own document; dangerouslySetInnerHTML here would make the
 * allowlist the only wall.
 *
 * Remote content is the read receipt. 72% of these messages carry at
 * least one tracker, and loading on open tells the sender the exact
 * moment the mail was read, which no later change can take back. So
 * remote sources arrive as data-blocked-src and stay blocked until the
 * reader asks, and the ask states its cost in the sender's terms rather
 * than offering a bare "load images". Nothing may preload: not a hover
 * preview, not a hidden measurement pass.
 *
 * The document renders on paper white in both themes, the way a PDF
 * viewer keeps paper white: mail markup assumes a light page, and
 * recoloring someone else's document is a worse lie than a bright
 * rectangle.
 */
export function HtmlMailBody({
  html,
  blockedCount,
  compact,
}: {
  html: string
  blockedCount: number
  compact?: boolean
}) {
  const [loadRemote, setLoadRemote] = useState(false)

  const srcdoc = useMemo(() => {
    // img-src only after the explicit ask; scripts stay impossible via
    // the sandbox regardless of what the CSP says.
    const csp = loadRemote
      ? "default-src 'none'; img-src https: http: data: cid:; style-src 'unsafe-inline'"
      : "default-src 'none'; style-src 'unsafe-inline'"
    const body = loadRemote
      ? html
          .replaceAll('data-blocked-srcset', 'srcset')
          .replaceAll('data-blocked-src', 'src')
      : html
    return [
      '<!doctype html><html><head>',
      `<meta http-equiv="Content-Security-Policy" content="${csp}">`,
      '<base target="_blank">',
      '<style>',
      'body{margin:12px;font:14px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;',
      'color:#1f2430;background:#fff;overflow-wrap:anywhere}',
      'img{max-width:100%;height:auto}',
      // A blocked image has no src; the browser's broken-image glyph would
      // read as a bug, and the load control already states the count.
      'img:not([src]){display:none}',
      'table{max-width:100%}',
      'a{color:#4f46e5}',
      '</style></head><body>',
      body,
      '</body></html>',
    ].join('')
  }, [html, loadRemote])

  return (
    <div className="space-y-2">
      {blockedCount > 0 && !loadRemote && (
        <div className="flex flex-wrap items-center gap-2">
          <Btn variant="outline" onClick={() => setLoadRemote(true)}>
            Load {blockedCount} remote image{blockedCount === 1 ? '' : 's'}
          </Btn>
          {/* The cost, stated BEFORE the action, in the sender's terms. */}
          <span className="text-[11px] text-[var(--x-ash)]">
            Loading them tells the sender the moment you read this.
          </span>
        </div>
      )}
      <iframe
        srcDoc={srcdoc}
        sandbox="allow-popups allow-popups-to-escape-sandbox"
        title="Message body"
        className={`${compact ? 'h-[40vh]' : 'h-[65vh]'} w-full rounded border border-[var(--x-hair)] bg-white`}
      />
    </div>
  )
}
