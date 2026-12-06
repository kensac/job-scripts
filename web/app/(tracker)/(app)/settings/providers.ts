/** Words for the providers this app knows; the API serves a provider as a
 *  string, so a new one shows by its own name until it has words here. */
export const PROVIDER_LABELS: Readonly<Record<string, string | undefined>> = {
  openai: 'OpenAI',
  anthropic: 'Anthropic (Claude)',
  xai: 'xAI (Grok)',
  deepseek: 'DeepSeek',
  gemini: 'Google (Gemini)',
  openai_compatible: 'Custom (OpenAI-compatible)',
}

export const PROVIDER_HINTS: Readonly<Record<string, string | undefined>> = {
  openai: 'Keys from platform.openai.com. Start with sk-.',
  anthropic: 'Keys from console.anthropic.com.',
  xai: 'Keys from console.x.ai.',
  deepseek: 'Keys from platform.deepseek.com.',
  gemini: 'Keys from aistudio.google.com/apikey.',
  openai_compatible:
    'Any service that speaks the OpenAI API, like a local model server. Needs the base URL too.',
}
