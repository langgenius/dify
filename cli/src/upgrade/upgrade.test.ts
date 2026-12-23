import type { Installer, Release, ReleaseSource, UpgradeDeps, UpgradeRequest } from './upgrade'
import type { ErrorCodeValue } from '@/errors/codes'
import { describe, expect, it } from 'vite-plus/test'
import { ErrorCode } from '@/errors/codes'
import { isNewer, runUpgrade } from './upgrade'

const GOOD_SHA = 'a'.repeat(64)

type World = {
  deps: UpgradeDeps
  log: string[]
}

type WorldOptions = {
  current?: string
  published?: Readonly<Record<string, string>>
  latest?: string
  stagedSha?: string
  checkFails?: boolean
  installFails?: boolean
  cancelDuringCheck?: boolean
  cancelDuringInstall?: boolean
}

function world(opts: WorldOptions = {}): World {
  const published = opts.published ?? { '1.21.0': GOOD_SHA }
  const latest = opts.latest ?? '1.21.0'
  const log: string[] = []
  const run = new AbortController()
  const lookup = (version: string): Release | null => {
    const sha256 = published[version]
    return sha256 === undefined ? null : { version, sha256 }
  }
  const source: ReleaseSource = {
    release: async (version) => lookup(version ?? latest),
    download: (release) => {
      log.push(`download ${release.version}`)
      return new ReadableStream<Uint8Array>()
    },
  }
  const installer: Installer = {
    stage: async () => {
      log.push('stage')
      return {
        sha256: opts.stagedSha ?? GOOD_SHA,
        check: async () => {
          log.push('check')
          if (opts.cancelDuringCheck === true) run.abort()
          if (opts.checkFails === true) throw new Error('exit 1')
        },
        install: async () => {
          log.push('install')
          if (opts.cancelDuringInstall === true) run.abort()
          if (opts.installFails === true) throw new Error('rename failed')
        },
        [Symbol.asyncDispose]: async () => {
          log.push('dispose')
        },
      }
    },
  }
  const deps: UpgradeDeps = {
    current: opts.current ?? '1.20.0',
    source,
    installer,
    notice: () => {},
    signal: run.signal,
  }
  return { deps, log }
}

const UNPINNED: UpgradeRequest = { dryRun: false }

describe('isNewer', () => {
  it.each([
    ['1.10.0', '1.9.0', true],
    ['1.19.5', '1.20.0', false],
    ['1.20.0', '1.20.0+build.7', false],
    ['1.21.0', '1.20.0-edge.abc1234', true],
    ['latest', '1.20.0', false],
    ['1.21.0', 'unknown', false],
  ])('%s newer than %s: %s', (candidate, current, newer) => {
    expect(isNewer(candidate, current)).toBe(newer)
  })
})

describe('runUpgrade', () => {
  it('installs a newer latest', async () => {
    const w = world()
    const result = await runUpgrade(UNPINNED, w.deps)
    expect(result).toEqual({ from: '1.20.0', to: '1.21.0', update_available: true, updated: true })
    expect(w.log).toEqual(['download 1.21.0', 'stage', 'check', 'install', 'dispose'])
  })

  it.each(['1.21.0', '1.22.0'])(
    'leaves a %s build alone when latest is 1.21.0',
    async (current) => {
      const w = world({ current })
      expect((await runUpgrade(UNPINNED, w.deps)).updated).toBe(false)
      expect(w.log).toEqual([])
    },
  )

  it.each(['1.20.0', '1.19.0'])('installs a pinned %s even when not newer', async (version) => {
    const w = world({ published: { [version]: GOOD_SHA } })
    const result = await runUpgrade({ version, dryRun: false }, w.deps)
    expect(result).toMatchObject({ to: version, update_available: false, updated: true })
    expect(w.log).toContain('install')
  })

  it('does not install when the sha256 differs, and disposes the staged build', async () => {
    const w = world({ stagedSha: 'b'.repeat(64) })
    await expect(runUpgrade(UNPINNED, w.deps)).rejects.toMatchObject({
      code: ErrorCode.UpgradeIntegrity,
    })
    expect(w.log).toEqual(['download 1.21.0', 'stage', 'dispose'])
  })

  it('does not install when the staged binary does not start', async () => {
    const w = world({ checkFails: true })
    await expect(runUpgrade(UNPINNED, w.deps)).rejects.toMatchObject({
      code: ErrorCode.UpgradeIntegrity,
    })
    expect(w.log).toEqual(['download 1.21.0', 'stage', 'check', 'dispose'])
  })

  it.each([
    ['passes', false],
    ['fails', true],
  ])('installs nothing after Ctrl-C in a start check that %s', async (_name, checkFails) => {
    const w = world({ cancelDuringCheck: true, checkFails })
    await expect(runUpgrade(UNPINNED, w.deps)).rejects.toMatchObject({ name: 'AbortError' })
    expect(w.log).toEqual(['download 1.21.0', 'stage', 'check', 'dispose'])
  })

  it('disposes the staged build when the swap fails', async () => {
    const w = world({ installFails: true })
    await expect(runUpgrade(UNPINNED, w.deps)).rejects.toThrow('rename failed')
    expect(w.log.at(-1)).toBe('dispose')
  })

  it('finishes a swap that Ctrl-C comes after', async () => {
    const w = world({ cancelDuringInstall: true })
    expect((await runUpgrade(UNPINNED, w.deps)).updated).toBe(true)
  })

  it.each<[string, UpgradeRequest, ErrorCodeValue]>([
    [
      'a latest release without a build is not yet available',
      UNPINNED,
      ErrorCode.UpgradeUnavailable,
    ],
    [
      'an unknown pin is a bad flag',
      { version: '9.9.9', dryRun: false },
      ErrorCode.UsageInvalidFlag,
    ],
  ])('%s', async (_name, request, code) => {
    const w = world({ published: {} })
    await expect(runUpgrade(request, w.deps)).rejects.toMatchObject({ code })
    expect(w.log).toEqual([])
  })
})
