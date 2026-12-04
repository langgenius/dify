import type { RequestInit, Response } from 'undici'
import type { Release, ReleaseSource } from './upgrade'
import { fetch } from 'undici'
import pkg from '@/../package.json'
import { BaseError } from '@/errors/base'
import { ErrorCode } from '@/errors/codes'
import { buildFetchInit } from '@/net/fetch-init'
import { proxyDispatcher } from '@/net/proxy'

export const RELEASE_BASE_ENV = 'DIFYCTL_RELEASE_BASE'
export const DEFAULT_RELEASE_BASE = 'https://github.com/langgenius/dify'

const NAMING = pkg.difyctl.release
const SMALL_REQUEST_TIMEOUT_MS = 10_000
const LOOPBACK_HOSTS: readonly string[] = ['localhost', '127.0.0.1', '[::1]']
const RELEASE_VERSION = /^\d+\.\d+\.\d+$/
const CHECKSUM_LINE = /^([0-9a-f]{64}) [ *](\S+)$/i
const HttpStatus = { NotFound: 404, RedirectFloor: 300, RedirectCeiling: 399 } as const

const OS_NAMES: Partial<Record<NodeJS.Platform, string>> = {
  linux: 'linux',
  darwin: 'darwin',
  win32: 'windows',
}

export type ReleaseTarget = Readonly<{ id: string; exe: boolean }>

export function releaseTarget(platform: NodeJS.Platform, arch: string): ReleaseTarget {
  const id = `${OS_NAMES[platform]}-${arch}`
  const target = NAMING.targets.find((candidate) => candidate.id === id)
  if (target === undefined)
    throw new BaseError({
      code: ErrorCode.UpgradeUnavailable,
      message: `difyctl is not built for ${platform}-${arch}`,
    })
  return target
}

export function assetName(version: string, target: ReleaseTarget): string {
  return `${NAMING.tagPrefix}${version}-${target.id}${target.exe ? '.exe' : ''}`
}

export function checksumsName(version: string): string {
  return `${NAMING.tagPrefix}${version}${NAMING.checksumsSuffix}`
}

function releaseBase(base: string): string {
  let url: URL
  try {
    url = new URL(base)
  } catch (cause) {
    throw new BaseError({
      code: ErrorCode.UsageInvalidFlag,
      message: `${RELEASE_BASE_ENV} must be a URL, got "${base}"`,
      cause,
    })
  }
  if (url.protocol !== 'https:' && !LOOPBACK_HOSTS.includes(url.hostname))
    throw new BaseError({
      code: ErrorCode.UsageInvalidFlag,
      message: `${RELEASE_BASE_ENV} must use https unless it points at this machine, got "${base}"`,
    })
  return url.href.replace(/\/+$/, '')
}

async function network<T>(url: string, call: () => Promise<T>): Promise<T> {
  try {
    return await call()
  } catch (cause) {
    throw new BaseError({
      code: ErrorCode.NetworkConnection,
      message: `network error calling GET ${url}`,
      cause,
    })
  }
}

function get(url: string, init: RequestInit): Promise<Response> {
  const dispatcher = proxyDispatcher()
  return network(url, () =>
    fetch(url, buildFetchInit({ ...init, method: 'GET' }, { insecure: false, dispatcher })),
  )
}

function unexpected(url: string, res: Response): BaseError {
  return new BaseError({
    code: ErrorCode.ServerError,
    message: `GET ${url} failed: HTTP ${res.status}`,
  })
}

function parseChecksums(url: string, text: string): ReadonlyMap<string, string> {
  const sums = new Map<string, string>()
  for (const line of text.split('\n').map((raw) => raw.trim())) {
    if (line === '') continue
    const match = CHECKSUM_LINE.exec(line)
    if (match === null)
      throw new BaseError({
        code: ErrorCode.ServerError,
        message: `${url} has a malformed line: ${line}`,
      })
    sums.set(match[2] as string, (match[1] as string).toLowerCase())
  }
  return sums
}

export type GithubReleasesOptions = Readonly<{
  base?: string
  target: ReleaseTarget
  timeoutMs?: number
}>

export function githubReleases(opts: GithubReleasesOptions): ReleaseSource {
  const base = releaseBase(opts.base ?? DEFAULT_RELEASE_BASE)
  const downloadUrl = (version: string, name: string) =>
    `${base}/releases/download/${version}/${name}`
  const small = () => AbortSignal.timeout(opts.timeoutMs ?? SMALL_REQUEST_TIMEOUT_MS)

  // The Dify release tag is the difyctl version; the redirect names the tag.
  async function latest(): Promise<string> {
    const url = `${base}/releases/latest`
    const res = await get(url, { redirect: 'manual', signal: small() })
    await res.body?.cancel()
    const location = res.headers.get('location')
    if (
      res.status < HttpStatus.RedirectFloor ||
      res.status > HttpStatus.RedirectCeiling ||
      location === null
    )
      throw unexpected(url, res)
    const version = new URL(location, url).pathname.split('/').at(-1) ?? ''
    if (!RELEASE_VERSION.test(version))
      throw new BaseError({
        code: ErrorCode.ServerError,
        message: `${url} points at "${version}", which is not a difyctl version`,
      })
    return version
  }

  async function checksums(version: string): Promise<ReadonlyMap<string, string> | null> {
    const url = downloadUrl(version, checksumsName(version))
    const res = await get(url, { signal: small() })
    if (res.status === HttpStatus.NotFound) {
      await res.body?.cancel()
      return null
    }
    if (!res.ok) throw unexpected(url, res)
    return parseChecksums(url, await network(url, () => res.text()))
  }

  return {
    release: async (pinned) => {
      const version = pinned ?? (await latest())
      const sha256 = (await checksums(version))?.get(assetName(version, opts.target))
      return sha256 === undefined ? null : ({ version, sha256 } satisfies Release)
    },
    download: async (release, signal) => {
      const url = downloadUrl(release.version, assetName(release.version, opts.target))
      const res = await get(url, { signal })
      if (!res.ok || res.body === null) throw unexpected(url, res)
      return res.body as ReadableStream<Uint8Array>
    },
  }
}
