'use client'

import { useState } from 'react'
import { Btn } from '@/app/admin/ui/kit'

export function CopyLinkButton({ url }: { url: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <Btn
      variant="outline"
      size="sm"
      onClick={() => {
        navigator.clipboard
          .writeText(url)
          .then(() => {
            setCopied(true)
            setTimeout(() => setCopied(false), 2000)
          })
          .catch(() => setCopied(false))
      }}
    >
      <span aria-live="polite">{copied ? 'Copied' : 'Copy link'}</span>
    </Btn>
  )
}
