import type { AiProvider } from '@/lib/jobs/tracker/types'

export const PROVIDER_LABELS: Record<AiProvider, string> = {
  openai: 'OpenAI',
  anthropic: 'Anthropic (Claude)',
  xai: 'xAI (Grok)',
  deepseek: 'DeepSeek',
  gemini: 'Google (Gemini)',
  openai_compatible: 'Custom (OpenAI-compatible)',
}

export const PROVIDER_HINTS: Record<AiProvider, string> = {
  openai: 'Keys from platform.openai.com. Start with sk-.',
  anthropic: 'Keys from console.anthropic.com.',
  xai: 'Keys from console.x.ai.',
  deepseek: 'Keys from platform.deepseek.com.',
  gemini: 'Keys from aistudio.google.com/apikey.',
  openai_compatible:
    'Any service that speaks the OpenAI API, like a local model server. Needs the base URL too.',
}
