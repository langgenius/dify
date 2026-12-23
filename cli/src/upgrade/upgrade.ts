import { BaseError } from '@/errors/base'
import { ErrorCode } from '@/errors/codes'
import { errorMessage } from '@/errors/message'

export type Release = Readonly<{ version: string; sha256: string }>

export type ReleaseSource = Readonly<{
  // No version: the build this one should move to next. A version: exactly that one.
  // null: no build is published for it.
  release: (version: string | undefined, signal: AbortSignal) => Promise<Release | null>
  // Lazy: the request starts at the first read.
  download: (release: Release, signal: AbortSignal) => AsyncIterable<Uint8Array>
}>

// A downloaded build beside the installed one; disposing removes it unless it was
// installed, and never rejects.
export type StagedBuild = AsyncDisposable &
  Readonly<{
    sha256: string
    /** Starts the build once; rejects unless it runs. */
    check: (signal: AbortSignal) => Promise<void>
    /** Takes no signal: a swap that has begun always finishes. */
    install: () => Promise<void>
  }>

export type Installer = Readonly<{
  stage: (bytes: AsyncIterable<Uint8Array>) => Promise<StagedBuild>
}>

export type UpgradeRequest = Readonly<{ version?: string; dryRun: boolean }>

export type UpgradeDeps = Readonly<{
  current: string
  source: ReleaseSource
  installer: Installer
  notice: (text: string) => void
  signal: AbortSignal
}>

export type UpgradeResult = Readonly<{
  from: string
  to: string
  update_available: boolean
  updated: boolean
}>

const CORE_VERSION = /^(\d+)\.(\d+)\.(\d+)/

function core(version: string): readonly number[] | undefined {
  return CORE_VERSION.exec(version)?.slice(1).map(Number)
}

// x.y.z compared as numbers; a version without that core is never newer.
export function isNewer(candidate: string, current: string): boolean {
  const a = core(candidate)
  const b = core(current)
  if (a === undefined || b === undefined) return false
  const at = a.findIndex((part, i) => part !== b[i])
  return at !== -1 && (a[at] as number) > (b[at] as number)
}

function missing(version: string | undefined): BaseError {
  return version === undefined
    ? new BaseError({
        code: ErrorCode.UpgradeUnavailable,
        message: 'the latest Dify release has no difyctl build for this platform yet',
        hint: 'try again later, or pass a version (`difyctl upgrade <v>`) to install a published build',
      })
    : new BaseError({
        code: ErrorCode.UsageInvalidFlag,
        message: `no difyctl build is published for version ${version}`,
      })
}

function integrity(message: string, cause?: unknown): BaseError {
  return new BaseError({
    code: ErrorCode.UpgradeIntegrity,
    message,
    hint: 'nothing was changed; run the upgrade again',
    cause,
  })
}

export async function runUpgrade(
  request: UpgradeRequest,
  deps: UpgradeDeps,
): Promise<UpgradeResult> {
  const release = await deps.source.release(request.version, deps.signal)
  if (release === null) throw missing(request.version)

  const result: UpgradeResult = {
    from: deps.current,
    to: release.version,
    update_available: isNewer(release.version, deps.current),
    updated: false,
  }
  const install = request.version !== undefined || result.update_available
  if (request.dryRun || !install) return result

  deps.notice(`downloading difyctl ${release.version}`)
  await using staged = await deps.installer.stage(deps.source.download(release, deps.signal))
  if (staged.sha256 !== release.sha256)
    throw integrity(`the downloaded difyctl ${release.version} does not match its sha256`)
  try {
    await staged.check(deps.signal)
  } catch (cause) {
    deps.signal.throwIfAborted()
    throw integrity(
      `the downloaded difyctl ${release.version} did not start: ${errorMessage(cause)}`,
      cause,
    )
  }
  // The last point Ctrl-C can stop at.
  deps.signal.throwIfAborted()
  await staged.install()
  return { ...result, updated: true }
}
