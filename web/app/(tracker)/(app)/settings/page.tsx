'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { KeyRound, Trash2 } from 'lucide-react'
import { toast } from 'sonner'
import {
  BandSkeleton,
  Btn,
  ConfirmBtn,
  Hint,
  Input,
  LoadState,
  Menu,
  Modal,
  Notice,
  PageHeader,
  Panel,
  PanelHead,
} from '@/app/admin/ui/kit'
import { useTracker } from '../../components/shell'
import {
  deleteApiKey,
  getModels,
  getSettings,
  putApiKey,
  putSettings,
} from '@/lib/jobs/tracker/client'
import {
  TrackerApiError,
  type AiProvider,
  type ModelCatalog,
  type TrackerSettings,
} from '@/lib/jobs/tracker/types'
import { AiSummary } from './ai-summary'
import { ModelList } from './model-list'
import { ModelParams } from './model-params'
import { PROVIDER_HINTS, PROVIDER_LABELS } from './providers'
import { UsageLimits, UsageSpend, useUsage } from './usage-section'

/**
 * AI & keys: which provider and model read your postings, and the
 * bring-your-own-key flow, the limits that apply, and what the AI has cost.
 */
export default function SettingsPage() {
  const { grants, refreshGrants } = useTracker()
  const usage = useUsage()
  const [settings, setSettings] = useState<TrackerSettings | null>(null)
  const [loadFailed, setLoadFailed] = useState(false)
  const [catalog, setCatalog] = useState<ModelCatalog | null>(null)
  const [provider, setProvider] = useState<AiProvider>('openai')
  const [baseUrl, setBaseUrl] = useState('')
  const [keyInput, setKeyInput] = useState('')
  const [customModel, setCustomModel] = useState('')
  const [saving, setSaving] = useState<string | null>(null)

  // Whether a load has ever succeeded, readable from the catch without
  // reaching into a state updater (a side effect there runs twice under
  // StrictMode and renders nothing when prev exists).
  const everLoaded = useRef(false)
  const [stale, setStale] = useState(false)
  // Bumped when a param save is refused, remounting the uncontrolled
  // numeric fields back to the account's real values.
  const [paramsResetKey, setParamsResetKey] = useState(0)
  const reload = useCallback(() => {
    getSettings()
      .then((s) => {
        everLoaded.current = true
        setSettings(s)
        setLoadFailed(false)
        setStale(false)
        setProvider(s.ai_provider)
        setBaseUrl(s.ai_base_url ?? '')
        if (s.ai_provider === 'openai_compatible') {
          setCustomModel(s.ai_model ?? '')
        }
      })
      .catch(() => {
        // Never synthesise settings. The old fallback claimed
        // has_byo_key:false and ai_provider:'openai' as the account's
        // real state, so a read failure told someone with a key that
        // they had none and offered to add one. "Brand-new account
        // mid-bootstrap" is a real case, but it is an EMPTY state, not
        // a read failure, and conflating them is what made this a lie.
        // A failed REFRESH is different again: the page keeps its last
        // loaded values and says they may be behind, since a save's
        // echo may not have landed.
        if (everLoaded.current) setStale(true)
        else setLoadFailed(true)
      })
  }, [])

  useEffect(() => {
    reload()
    getModels()
      .then(setCatalog)
      .catch(() => {})
  }, [reload])

  const saveKey = () => {
    const key = keyInput.trim()
    if (!key) return
    if (provider === 'openai_compatible' && !baseUrl.trim()) {
      toast('A custom provider needs its base URL.')
      return
    }
    setSaving('key')
    putApiKey(key, provider, baseUrl.trim() || undefined)
      .then(() => {
        // Write-only by design: never echoed back, cleared on save.
        setKeyInput('')
        toast.success('Key saved. AI runs on your key now.')
        reload()
        refreshGrants()
      })
      .catch((e: unknown) => {
        // The API's 400s (INVALID_BASE_URL, INVALID_PARAMS) carry human
        // messages; show them verbatim.
        toast.error(
          e instanceof TrackerApiError && e.status === 400
            ? e.message
            : 'could not save the key',
        )
      })
      .finally(() => setSaving(null))
  }

  const removeKey = () => {
    setSaving('remove')
    deleteApiKey()
      .then(() => {
        toast.success('Key removed.')
        reload()
        refreshGrants()
      })
      .catch(() => toast.error('could not remove the key'))
      .finally(() => setSaving(null))
  }

  // A model switch changes what every later run costs and answers, and one
  // click in the list used to make it. It now waits for a confirm.
  const [pendingModel, setPendingModel] = useState<string | null>(null)

  const saveModel = (model: string | null) => {
    setSaving('model')
    const target = catalog?.providers.find((p) =>
      p.models.some((m) => m.model === model),
    )
    const entry = target?.models.find((m) => m.model === model)
    // Keep compatible controls, but do not carry an Opus effort onto Haiku
    // or a temperature control onto a provider that rejects it.
    const params =
      entry && target
        ? Object.fromEntries(
            Object.entries(settings?.ai_params ?? {}).filter(([key, value]) => {
              if (!target.params.includes(key)) return false
              if (
                (key === 'effort' || key === 'reasoning_effort') &&
                entry.reasoning_accepts
              ) {
                return entry.reasoning_accepts.includes(String(value))
              }
              return true
            }),
          )
        : undefined
    putSettings({ ai_model: model, ...(params ? { ai_params: params } : {}) })
      .then(() => {
        toast.success(
          model ? `Model set to ${model}.` : 'Back to the default model.',
        )
        reload()
      })
      .catch((e: unknown) => {
        toast.error(
          e instanceof TrackerApiError ? e.message : 'could not save the model',
        )
      })
      .finally(() => setSaving(null))
  }

  const saveParam = (key: string, value: string) => {
    const params = { ...(settings?.ai_params ?? {}) }
    if (value === '') delete params[key]
    else if (key === 'max_output_tokens' || key === 'temperature') {
      params[key] = Number(value)
    } else params[key] = value
    putSettings({ ai_params: params })
      .then(() => reload())
      .catch((e: unknown) => {
        // The account still holds the old value; remount the fields so
        // the refused number does not sit in the DOM as if saved.
        setParamsResetKey((k) => k + 1)
        toast.error(
          e instanceof TrackerApiError && e.code === 'INVALID_PARAMS'
            ? e.message
            : 'could not save that setting',
        )
      })
  }

  // Every catalog model comes back, with `eligible` and a printable
  // `reason` on the ones this account cannot run (DESIGN's
  // eligible-plus-reason contract: a silently missing option reads as a
  // bug and sends the reader hunting). An ABSENT eligible means eligible:
  // older deployments list only runnable models.
  // Owner-key users can get MULTIPLE provider sections (openai + anthropic).
  const providerSections =
    catalog?.providers.filter((p) => p.models.length > 0) ?? []
  const activeModel =
    settings?.ai_model ?? providerSections[0]?.default_model ?? null
  // The knobs shown belong to the provider whose model is active.
  const paramsProvider =
    providerSections.find((p) =>
      p.models.some((m) => m.model === activeModel),
    ) ??
    catalog?.providers.find(
      (p) => p.provider === (settings?.ai_provider ?? 'openai'),
    ) ??
    catalog?.providers[0]
  const addableProviders =
    catalog?.addable_providers ?? (Object.keys(PROVIDER_LABELS) as AiProvider[])
  const activeEntry = paramsProvider?.models.find(
    (m) => m.model === activeModel,
  )

  return (
    <div>
      <Modal
        open={pendingModel !== null}
        onClose={() => setPendingModel(null)}
        title="Switch model?"
        footer={
          <>
            <Btn variant="outline" onClick={() => setPendingModel(null)}>
              Cancel
            </Btn>
            <Btn
              variant="primary"
              disabled={saving !== null}
              onClick={() => {
                const model = pendingModel
                setPendingModel(null)
                saveModel(model)
              }}
            >
              Switch to {pendingModel}
            </Btn>
          </>
        }
      >
        <p className="text-sm text-[var(--x-slate)]">
          From{' '}
          <span className="font-mono text-[var(--x-ink)]">
            {activeModel ?? 'the default'}
          </span>{' '}
          to{' '}
          <span className="font-mono text-[var(--x-ink)]">{pendingModel}</span>.
          Every filter run, verdict and drafted answer from now on uses the new
          model, at its price. Answers already given stay as they are.
        </p>
      </Modal>
      <PageHeader
        title="AI &amp; keys"
        description="Which AI provider and model read your postings, whose key pays, and what it has cost."
      />

      {loadFailed && (
        <Panel className="mb-4">
          <LoadState state="error" noun="your AI settings" />
          <Btn variant="outline" className="mt-2" onClick={reload}>
            Try again
          </Btn>
        </Panel>
      )}
      {stale && (
        <Notice
          tone="warn"
          className="mb-4"
          actions={
            <Btn variant="outline" onClick={reload}>
              Refresh
            </Btn>
          }
        >
          Could not refresh after the last change; the values shown may be
          behind what the account holds.
        </Notice>
      )}

      {!loadFailed && settings && (
        <div className="mb-4">
          <AiSummary
            settings={settings}
            grants={grants}
            providerSections={providerSections}
          />
        </div>
      )}
      {!loadFailed && settings === null && (
        <div className="mb-4">
          <BandSkeleton caption />
        </div>
      )}

      {/* Every control below reads `settings`, and with it unread the
          optional chaining renders "no key, OpenAI" as if it were the
          answer. Withhold them rather than let a failed read decide. */}
      {!loadFailed && (
        <div className="grid items-start gap-4 lg:grid-cols-[minmax(300px,380px)_1fr]">
          <div className="space-y-4 lg:sticky lg:top-4">
            <Panel>
              <PanelHead
                title="Your AI key"
                description={
                  <>
                    Bring a key from any supported provider.{' '}
                    <Hint text="It is encrypted on the server and never shown again, to anyone, including you. Saving a new key replaces the old one and resets the model choice.">
                      details
                    </Hint>
                  </>
                }
              />
              <div className="mt-3 space-y-2">
                <div className="flex flex-wrap gap-2">
                  <Menu
                    required
                    value={provider}
                    onChange={(v) => setProvider((v as AiProvider) ?? 'openai')}
                    placeholder="OpenAI"
                    label="AI provider"
                    options={addableProviders.map((prov) => ({
                      value: prov,
                      label: PROVIDER_LABELS[prov],
                    }))}
                  />
                  {provider === 'openai_compatible' && (
                    <Input
                      aria-label="Base URL"
                      className="min-w-0 flex-1 font-mono text-xs"
                      placeholder="https://my-model-server.example/v1"
                      value={baseUrl}
                      onChange={(e) => setBaseUrl(e.target.value)}
                    />
                  )}
                </div>
                <div className="flex flex-wrap gap-2">
                  <Input
                    aria-label="AI API key"
                    type="password"
                    autoComplete="off"
                    className="min-w-0 flex-1 font-mono text-xs"
                    placeholder={
                      settings?.has_byo_key
                        ? 'a key is saved (hidden)'
                        : 'paste your key'
                    }
                    value={keyInput}
                    onChange={(e) => setKeyInput(e.target.value)}
                  />
                  <Btn
                    variant="primary"
                    onClick={saveKey}
                    disabled={saving !== null || !keyInput.trim()}
                  >
                    <KeyRound className="h-3.5 w-3.5" strokeWidth={1.5} />
                    {saving === 'key' ? 'Saving…' : 'Save key'}
                  </Btn>
                  {settings?.has_byo_key && (
                    // Two-step: the stored key is never shown again to
                    // anyone, so deleting it in one click was the lone
                    // unconfirmed destructive action on the page.
                    <ConfirmBtn
                      variant="ghost"
                      confirm="Remove your key?"
                      onConfirm={removeKey}
                      disabled={saving !== null}
                      title="Remove your key and go back to the default setup"
                    >
                      <Trash2 className="h-3.5 w-3.5" strokeWidth={1.5} />{' '}
                      Remove key
                    </ConfirmBtn>
                  )}
                </div>
              </div>
              <p className="mt-2 text-xs text-[var(--x-ash)]">
                {PROVIDER_HINTS[provider]}
              </p>
            </Panel>
            <UsageLimits {...usage} />
          </div>

          <Panel>
            <PanelHead
              title="Model"
              description="Which AI model reads your postings. This list is what your current key can run; adding your own key unlocks more."
            />
            <ModelList
              providerSections={providerSections}
              activeModel={activeModel}
              disabled={saving !== null}
              onPick={setPendingModel}
            />
            {settings?.ai_provider === 'openai_compatible' && (
              <div className="mt-3 flex flex-wrap gap-2">
                <Input
                  aria-label="Model name"
                  className="min-w-0 flex-1 font-mono text-xs"
                  placeholder="model name, e.g. llama-3.3-70b"
                  value={customModel}
                  onChange={(e) => setCustomModel(e.target.value)}
                />
                <Btn
                  variant="outline"
                  disabled={saving !== null || !customModel.trim()}
                  onClick={() => setPendingModel(customModel.trim())}
                >
                  Set model
                </Btn>
              </div>
            )}

            {paramsProvider && paramsProvider.params.length > 0 && (
              <ModelParams
                params={paramsProvider.params}
                reasoningAccepts={activeEntry?.reasoning_accepts}
                values={settings?.ai_params}
                resetKey={paramsResetKey}
                onSave={saveParam}
              />
            )}
          </Panel>
        </div>
      )}
      {!loadFailed && <UsageSpend usage={usage.usage} />}
    </div>
  )
}
