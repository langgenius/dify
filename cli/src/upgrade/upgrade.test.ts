import type { Installer, Release, ReleaseSource, UpgradeDeps, UpgradeRequest } from './upgrade'
import type { ErrorCodeValue } from '@/errors/codes'
import { describe, expect, it } from 'vite-plus/test'
import { ErrorCode } from '@/errors/codes'
import { isNewer, runUpgrade } from './upgrade'

const GOOD_SHA = 'a'.repeat(64)
const STAGED = '/bin/.difyctl.upgrade.1'

type World = {
  deps: UpgradeDeps
  log: string[]
}

type WorldOptions = {
  current?: string
  published?: Readonly<Record<string, string>>
  latest?: string
  stagedSha?: string
  probeFails?: boolean
  commitFails?: boolean
  cancelDuringProbe?: boolean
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
      return { file: STAGED, sha256: opts.stagedSha ?? GOOD_SHA }
    },
    commit: async (file) => {
      log.push(`commit ${file}`)
      if (opts.commitFails === true) throw new Error('rename failed')
    },
    discard: async (file) => {
      log.push(`discard ${file}`)
    },
  }
  const deps: UpgradeDeps = {
    current: opts.current ?? '1.20.0',
    source,
    installer,
    probe: async (file) => {
      log.push(`probe ${file}`)
      if (opts.cancelDuringProbe === true) run.abort()
      if (opts.probeFails === true) throw new Error('exit 1')
    },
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
    expect(w.log).toEqual(['download 1.21.0', 'stage', `probe ${STAGED}`, `commit ${STAGED}`])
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
    expect(w.log).toContain(`commit ${STAGED}`)
  })

  it('does not commit when the sha256 differs, and discards the staged file', async () => {
    const w = world({ stagedSha: 'b'.repeat(64) })
    await expect(runUpgrade(UNPINNED, w.deps)).rejects.toMatchObject({
      code: ErrorCode.UpgradeIntegrity,
    })
    expect(w.log).toEqual(['download 1.21.0', 'stage', `discard ${STAGED}`])
  })

  it('does not commit when the staged binary does not start', async () => {
    const w = world({ probeFails: true })
    await expect(runUpgrade(UNPINNED, w.deps)).rejects.toMatchObject({
      code: ErrorCode.UpgradeIntegrity,
    })
    expect(w.log).toEqual(['download 1.21.0', 'stage', `probe ${STAGED}`, `discard ${STAGED}`])
  })

  it.each([
    ['passes', false],
    ['fails', true],
  ])('installs nothing after Ctrl-C in a start check that %s', async (_name, probeFails) => {
    const w = world({ cancelDuringProbe: true, probeFails })
    await expect(runUpgrade(UNPINNED, w.deps)).rejects.toMatchObject({ name: 'AbortError' })
    expect(w.log).toEqual(['download 1.21.0', 'stage', `probe ${STAGED}`, `discard ${STAGED}`])
  })

  it('discards the staged file when the swap fails', async () => {
    const w = world({ commitFails: true })
    await expect(runUpgrade(UNPINNED, w.deps)).rejects.toThrow('rename failed')
    expect(w.log.at(-1)).toBe(`discard ${STAGED}`)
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
