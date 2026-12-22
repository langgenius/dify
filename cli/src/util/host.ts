import { BaseError } from '@/errors/base'
import { ErrorCode } from '@/errors/codes'

export type UnixServer = Readonly<{
  socketPath: string
  basePath: string
}>

const UNIX_SCHEME = 'http+unix:'

/**
 * Parse and validate an `http+unix://<percent-encoded-socket-path>[/<base-path>]` server URL.
 *
 * Returns `undefined` when `server` does not use the `http+unix:` scheme.
 * Throws `BaseError(UsageInvalidFlag)` when an `http+unix:` URL has an empty/invalid
 * percent-encoded socket path, a relative or NUL-containing path, or forbidden URL parts
 * (`username`, `password`, `port`, `search`, `hash`).
 */
export function parseUnixServer(server: string): UnixServer | undefined {
  let url: URL
  try {
    url = new URL(server)
  } catch (cause) {
    if (/^http\+unix:/i.test(server)) {
      throw new BaseError({
        code: ErrorCode.UsageInvalidFlag,
        message: `invalid http+unix server URL: "${server}"`,
        cause,
      })
    }
    return undefined
  }
  if (url.protocol !== UNIX_SCHEME) return undefined

  if (
    url.host === '' ||
    url.username !== '' ||
    url.password !== '' ||
    url.port !== '' ||
    url.search !== '' ||
    url.hash !== ''
  ) {
    throw new BaseError({
      code: ErrorCode.UsageInvalidFlag,
      message: `invalid http+unix server URL: "${server}"`,
    })
  }

  let socketPath: string
  try {
    socketPath = decodeURIComponent(url.host)
  } catch (cause) {
    throw new BaseError({
      code: ErrorCode.UsageInvalidFlag,
      message: `invalid percent-encoded socket path in "${server}"`,
      cause,
    })
  }

  if (!socketPath.startsWith('/') || socketPath.length <= 1 || socketPath.includes('\0')) {
    throw new BaseError({
      code: ErrorCode.UsageInvalidFlag,
      message: `http+unix socket path must be an absolute path without NUL bytes: "${server}"`,
    })
  }

  const basePath = url.pathname.replace(/\/+$/, '')
  return { socketPath, basePath }
}

export function openAPIBase(host: string): string {
  return `${host.replace(/\/+$/, '')}/openapi/v1/`
}

export type ResolveHostOptions = {
  raw: string
  insecure: boolean
}

export function resolveHost(opts: ResolveHostOptions): string {
  let raw = opts.raw.trim()
  if (!raw.includes('://')) raw = `https://${raw}`
  let url: URL
  try {
    url = new URL(raw)
  } catch (err) {
    throw new BaseError({
      code: ErrorCode.UsageInvalidFlag,
      message: `host parse: ${(err as Error).message}`,
    })
  }
  url.pathname = url.pathname.replace(/\/+$/, '')
  if (url.protocol !== 'https:' && !(opts.insecure && url.protocol === 'http:')) {
    throw new BaseError({
      code: ErrorCode.UsageInvalidFlag,
      message: 'only https:// hosts are accepted',
      hint: 'add --insecure to allow http:// (local-dev only; user_code/device_code travel plaintext)',
    })
  }
  const out = url.toString()
  return out.endsWith('/') ? out.slice(0, -1) : out
}

export function bareHost(raw: string): string {
  try {
    const u = new URL(raw)
    return u.host !== '' ? u.host : raw
  } catch {
    return raw
  }
}

export function validateVerificationURI(raw: string, insecure: boolean): void {
  let url: URL
  try {
    url = new URL(raw.trim())
  } catch {
    throw new BaseError({
      code: ErrorCode.Unknown,
      message: `server returned invalid verification_uri "${raw}"`,
    })
  }
  if (url.protocol !== 'https:' && !(insecure && url.protocol === 'http:')) {
    throw new BaseError({
      code: ErrorCode.Unknown,
      message: `server returned verification_uri with unsupported scheme "${url.protocol.replace(':', '')}"`,
      hint: 'expected https:// (use --insecure to allow http:// on local-dev hosts)',
    })
  }
  if (url.host === '')
    throw new BaseError({
      code: ErrorCode.Unknown,
      message: `server returned verification_uri without host: "${raw}"`,
    })
}
