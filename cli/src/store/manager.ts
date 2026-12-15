import type { StorageMode } from './store'
import type { TokensFile, TokenStore } from './token-store'
import { randomUUID } from 'node:crypto'
import { getEnv, platform } from '@/sys'
import { FileTokenStore, KeychainTokenStore } from './token-store'

const KEYRING_SERVICE = 'difyctl'
const LINUX = 'linux'
const DBUS_SESSION = 'DBUS_SESSION_BUS_ADDRESS'

const PROBE_HOST = '__difyctl_probe__'
// Each probe gets its own entry, so logins running at once in other config dirs cannot remove it.
const PROBE_EMAIL_PREFIX = '__difyctl_probe__'
const PROBE_VALUE = 'probe-v1'

export type GetTokenStoreOptions = {
  readonly file: TokensFile
  /** The saved login's device id; null for a login saved before device ids. */
  readonly deviceId: string | null
  readonly factory?: {
    readonly keyring?: () => TokenStore
    readonly file?: () => TokenStore
  }
}

export type DetectTokenStoreOptions = Omit<GetTokenStoreOptions, 'deviceId'> & {
  readonly skipKeyring?: boolean
}

/**
 * Without a DBus session, the Linux keyring falls back to the kernel keyutils
 * store: the probe round-trips, but the token is gone when the session ends.
 */
export function keyringDurable(): boolean {
  return platform() !== LINUX || Boolean(getEnv(DBUS_SESSION))
}

const TOKEN_STORE_OPENERS: Record<StorageMode, (opts: GetTokenStoreOptions) => TokenStore> = {
  file: (opts) => opts.factory?.file?.() ?? new FileTokenStore(opts.file),
  keychain: (opts) =>
    opts.factory?.keyring?.() ?? new KeychainTokenStore(KEYRING_SERVICE, opts.deviceId),
}

/**
 * Decide which credential backend to use by probing the OS keyring with a
 * write/read/remove round-trip. The probe MUTATES the keyring, so call this
 * only where a credential is about to be written anyway (login).
 */
export async function detectTokenStore(
  opts: DetectTokenStoreOptions,
): Promise<{ store: TokenStore; mode: StorageMode }> {
  // The probe entry has a name of its own, so it needs no device id.
  const probeOpts: GetTokenStoreOptions = { ...opts, deviceId: null }
  if (opts.skipKeyring === true || !keyringDurable())
    return { store: TOKEN_STORE_OPENERS.file(probeOpts), mode: 'file' }
  try {
    const k = TOKEN_STORE_OPENERS.keychain(probeOpts)
    const probeEmail = `${PROBE_EMAIL_PREFIX}${randomUUID()}`
    await k.write(PROBE_HOST, probeEmail, PROBE_VALUE)
    let got = ''
    try {
      got = await k.read(PROBE_HOST, probeEmail)
    } finally {
      await k.remove(PROBE_HOST, probeEmail)
    }
    if (got === PROBE_VALUE) return { store: k, mode: 'keychain' }
  } catch {
    /* keyring unavailable → fall through to file */
  }
  return { store: TOKEN_STORE_OPENERS.file(probeOpts), mode: 'file' }
}

/**
 * Construct the credential backend the registry already recorded at login.
 */
export function getTokenStore(mode: StorageMode, opts: GetTokenStoreOptions): TokenStore {
  return TOKEN_STORE_OPENERS[mode](opts)
}
