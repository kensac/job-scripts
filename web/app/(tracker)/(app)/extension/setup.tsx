'use client'

import { useCallback, useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import {
  Btn,
  ConfirmBtn,
  ConnectionFooter,
  ConnectionRows,
  Ledger,
  LedgerHead,
  Notice,
  PageHeader,
  Panel,
  PanelHead,
  Tag,
  Td,
  Th,
  Tr,
  fetchListJson,
  useConnection,
} from '@/app/admin/ui/kit'
import { formatDate } from '@/lib/date'
import {
  BRIDGE_WAIT_MS,
  EXTENSION_ZIP,
  askPair,
  askStatus,
  readExtensionMessage,
  tokenName,
  unencrypted,
  type ExtensionStatus,
} from '@/lib/jobs/tracker/extension-pairing'
import {
  mintToken,
  revokeToken,
  type AccessToken,
  type AccessTokens,
} from '@/lib/jobs/tracker/client/tokens'
import { BASE_PATH } from '@/lib/base-path'

type Extension =
  | { kind: 'looking' }
  | { kind: 'absent' }
  | { kind: 'present'; status: ExtensionStatus }

type Pairing =
  | { kind: 'idle' }
  | { kind: 'minting' }
  /** A token is out to the extension; `opened` once its window asked. */
  | { kind: 'waiting'; tokenId: number; opened: boolean }
  | { kind: 'paired' }
  | { kind: 'declined' }
  | { kind: 'failed'; message: string }

/**
 * Set up the extension: whether the browser extension is installed, paired
 * with this Job Tracker and accepted by it; Pair, which creates a personal
 * access token for this browser and hands it to the extension; and the
 * person's tokens, each revocable. The handshake is
 * lib/jobs/tracker/extension-pairing.ts. Nothing is paired until the person
 * confirms in the extension's own window, and a token the extension did not
 * take is revoked here.
 */
export function ExtensionSetup({ instance }: { instance: string | null }) {
  const [extension, setExtension] = useState<Extension>({ kind: 'looking' })
  const [pairing, setPairing] = useState<Pairing>({ kind: 'idle' })
  const [insecure, setInsecure] = useState(false)
  // The token handed to the extension, read by the message listener.
  const pending = useRef<number | null>(null)

  const tokens = useConnection<AccessToken, AccessTokens>({
    query: 'tokens',
    nodeKey: (t) => t.id,
    fetchPage: (after, first, signal) => {
      const q = new URLSearchParams({ first: String(first) })
      if (after) q.set('after', after)
      return fetchListJson(`${BASE_PATH}/api/v1/auth/tokens?${q}`, signal)
    },
  })
  const { refresh } = tokens

  // A token the extension did not take is no use to anyone: revoke it.
  const discard = useCallback(
    (id: number) => {
      revokeToken(id)
        .catch(() =>
          toast.error(
            'Could not revoke the unused token; revoke it in the list below.',
          ),
        )
        .finally(refresh)
    },
    [refresh],
  )

  useEffect(() => {
    setInsecure(unencrypted(window.location))
    const settle = (next: Pairing) => {
      pending.current = null
      setPairing(next)
    }
    const onMessage = (event: MessageEvent) => {
      const msg = readExtensionMessage(event, window)
      if (!msg) return
      if (msg.type === 'status') {
        setExtension({ kind: 'present', status: msg })
        return
      }
      const id = pending.current
      if (id === null) return
      if (msg.outcome === 'opened') {
        setPairing({ kind: 'waiting', tokenId: id, opened: true })
      } else if (msg.outcome === 'paired') {
        settle({ kind: 'paired' })
        refresh()
      } else {
        discard(id)
        settle(
          msg.outcome === 'declined'
            ? { kind: 'declined' }
            : {
                kind: 'failed',
                message: msg.error ?? 'The extension refused the request.',
              },
        )
      }
    }
    window.addEventListener('message', onMessage)
    askStatus(window)
    const absent = window.setTimeout(
      () =>
        setExtension((e) => (e.kind === 'looking' ? { kind: 'absent' } : e)),
      BRIDGE_WAIT_MS,
    )
    return () => {
      window.removeEventListener('message', onMessage)
      window.clearTimeout(absent)
    }
  }, [discard, refresh])

  const pair = () => {
    setPairing({ kind: 'minting' })
    mintToken(tokenName(navigator.userAgent, new Date()))
      .then((minted) => {
        pending.current = minted.id
        setPairing({ kind: 'waiting', tokenId: minted.id, opened: false })
        askPair(window, minted.token)
        refresh()
      })
      .catch((e: unknown) =>
        setPairing({
          kind: 'failed',
          message: e instanceof Error ? e.message : 'Could not create a token.',
        }),
      )
  }

  const cancel = () => {
    if (pairing.kind !== 'waiting') return
    pending.current = null
    discard(pairing.tokenId)
    setPairing({ kind: 'idle' })
  }

  const revoke = (id: number) =>
    revokeToken(id)
      .then(() => {
        tokens.update((nodes) => nodes.filter((t) => t.id !== id))
        // The extension may have been holding that one.
        askStatus(window)
      })
      .catch((e: unknown) =>
        toast.error(
          e instanceof Error ? e.message : 'Could not revoke the token.',
        ),
      )

  const status = extension.kind === 'present' ? extension.status : null
  const busy = pairing.kind === 'minting' || pairing.kind === 'waiting'

  return (
    <div className="mx-auto max-w-3xl space-y-4">
      <PageHeader
        title="Set up the extension"
        description="The browser extension fills application forms from your profile. Install it, then pair it with this Job Tracker: it gets an access token of its own, which you can revoke here."
      />

      {insecure && (
        <Notice tone="warn">
          This Job Tracker is served over plain http, so the token you pair with
          crosses the network unencrypted.
        </Notice>
      )}

      <Panel className="space-y-3">
        <PanelHead
          title="This browser"
          description={instance ? `Job Tracker at ${instance}` : undefined}
          actions={
            status ? (
              <Btn
                variant={
                  status.paired && status.signedIn ? 'outline' : 'primary'
                }
                disabled={busy}
                onClick={pair}
              >
                {status.paired ? 'Pair again' : 'Pair'}
              </Btn>
            ) : (
              <Btn
                variant={extension.kind === 'absent' ? 'primary' : 'outline'}
                href={EXTENSION_ZIP}
              >
                Download the extension
              </Btn>
            )
          }
        />
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
          <dt className="text-[var(--x-slate)]">Installed</dt>
          <dd>
            {extension.kind === 'looking' ? (
              <Tag tone="quiet">looking</Tag>
            ) : status ? (
              <>
                <Tag tone="good">yes</Tag>
                {status.version && (
                  <span className="ml-2 text-[var(--x-slate)] tabular-nums">
                    {status.version}
                  </span>
                )}
              </>
            ) : (
              <Tag tone="warn">not found</Tag>
            )}
          </dd>
          <dt className="text-[var(--x-slate)]">Paired</dt>
          <dd>
            {!status ? (
              <Tag tone="quiet">unknown</Tag>
            ) : status.paired ? (
              <Tag tone="good">with this Job Tracker</Tag>
            ) : status.connected ? (
              <Tag tone="warn">through your session, not a token</Tag>
            ) : (
              <Tag tone="neutral">no</Tag>
            )}
          </dd>
          <dt className="text-[var(--x-slate)]">Accepted</dt>
          <dd>
            {!status || !status.connected ? (
              <Tag tone="quiet">not paired</Tag>
            ) : status.signedIn === true ? (
              <Tag tone="good">yes</Tag>
            ) : status.signedIn === false ? (
              <Tag tone="danger">refused: pair again</Tag>
            ) : (
              <Tag tone="warn">could not check</Tag>
            )}
          </dd>
        </dl>

        {status?.error && (
          <Notice tone="danger">The extension said: {status.error}</Notice>
        )}
        <PairingNotice pairing={pairing} onCancel={cancel} />

        {extension.kind === 'absent' && (
          <div className="space-y-2 text-sm text-[var(--x-slate)]">
            <p>
              The extension did not answer on this page. If it is installed and
              you opened this page from another one here, reload it. Otherwise:
            </p>
            <ol className="list-decimal space-y-1 pl-5">
              <li>Download the extension and unzip it.</li>
              <li>
                At chrome://extensions, turn on Developer mode, choose Load
                unpacked, and pick the unzipped folder.
              </li>
              <li>Reload this page and choose Pair.</li>
            </ol>
          </div>
        )}
        {status && (
          <p className="text-sm text-[var(--x-slate)]">
            Pair opens the extension&apos;s own window to confirm this address;
            nothing is stored until you confirm there. A new version is the{' '}
            <a
              className="underline decoration-dotted underline-offset-2"
              href={EXTENSION_ZIP}
            >
              latest release
            </a>
            ; replace the folder and choose Reload at chrome://extensions.
          </p>
        )}
      </Panel>

      <Panel flush>
        <PanelHead
          flush
          title="Access tokens"
          description="Each browser you pair holds one. Revoke a token and the browser holding it stops working with this Job Tracker until it is paired again."
        />
        <Ledger>
          <LedgerHead>
            <Th>Name</Th>
            <Th>Created</Th>
            <Th>Last used</Th>
            <Th />
          </LedgerHead>
          <tbody>
            {tokens.nodes.map((t) => (
              <Tr key={t.id}>
                <Td>{t.name}</Td>
                <Td muted nowrap>
                  {formatDate(t.created_at)}
                </Td>
                <Td muted nowrap>
                  {t.last_used_at ? formatDate(t.last_used_at) : 'never'}
                </Td>
                <Td className="text-right">
                  <ConfirmBtn
                    size="sm"
                    variant="outline"
                    className="text-[var(--x-danger)]"
                    confirm="Revoke?"
                    aria-label={`Revoke ${t.name}`}
                    onConfirm={() => void revoke(t.id)}
                  >
                    Revoke
                  </ConfirmBtn>
                </Td>
              </Tr>
            ))}
            <ConnectionRows
              list={tokens}
              cells={['wide', 'short', 'short', 'short']}
            />
          </tbody>
        </Ledger>
        <ConnectionFooter
          list={tokens}
          noun="tokens"
          empty="No access tokens. Pair a browser and its token appears here."
        />
      </Panel>
    </div>
  )
}

function PairingNotice({
  pairing,
  onCancel,
}: {
  pairing: Pairing
  onCancel: () => void
}) {
  switch (pairing.kind) {
    case 'minting':
      return <Notice tone="quiet">Creating a token for this browser.</Notice>
    case 'waiting':
      return (
        <Notice
          tone="accent"
          actions={
            <Btn size="sm" onClick={onCancel}>
              Cancel
            </Btn>
          }
        >
          {pairing.opened
            ? 'Confirm the address in the extension’s window to finish pairing.'
            : 'Handing the token to the extension.'}
        </Notice>
      )
    case 'paired':
      return (
        <Notice tone="good">
          Paired. The extension uses its own token now.
        </Notice>
      )
    case 'declined':
      return (
        <Notice tone="quiet">
          Pairing was cancelled in the extension, and its token revoked.
        </Notice>
      )
    case 'failed':
      return <Notice tone="danger">Could not pair: {pairing.message}</Notice>
    default:
      return null
  }
}
