import type { Installer, Release, ReleaseSource, UpgradeDeps, UpgradeRequest } from './upgrade'
import { describe, expect, it } from 'vite-plus/test'
import { ErrorCode } from '@/errors/codes'
import { isNewer, runUpgrade } from './upgrade'

const GOOD_SHA = 'a'.repeat(64)
const STAGED = '/bin/.difyctl.upgrade.1'

type World = {
  deps: UpgradeDeps
  log: string[]
  recorded: string[]
}

type WorldOptions = {
  current?: string
  published?: Readonly<Record<string, string>>
  latest?: string
  stagedSha?: string
  probeFails?: boolean
  commitFails?: boolean
}

function world(opts: WorldOptions = {}): World {
  const published = opts.published ?? { '1.21.0': GOOD_SHA }
  const latest = opts.latest ?? '1.21.0'
  const log: string[] = []
  const recorded: string[] = []
  const lookup = (version: string): Release | null => {
    const sha256 = published[version]
    return sha256 === undefined ? null : { version, sha256 }
  }
  const source: ReleaseSource = {
    release: async (version) => lookup(version ?? latest),
    download: async (release) => {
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
      if (opts.probeFails === true) throw new Error('exit 1')
    },
    record: async (version) => {
      recorded.push(version)
    },
    notice: () => {},
    signal: new AbortController().signal,
  }
  return { deps, log, recorded }
}

const UNPINNED: UpgradeRequest = { check: false }

describe('isNewer', () => {
  it.each([
    ['1.21.0', '1.20.0', true],
    ['1.20.1', '1.20.0', true],
    ['2.0.0', '1.99.99', true],
    ['1.20.0', '1.20.0', false],
    ['1.19.5', '1.20.0', false],
    ['1.10.0', '1.9.0', true],
    ['1.20.0', '1.20.0+build.7', false],
    ['1.21.0', '1.20.0-edge.abc1234', true],
    ['latest', '1.20.0', false],
    ['1.21.0', 'unknown', false],
  ])('%s newer than %s: %s', (candidate, current, newer) => {
    expect(isNewer(candidate, current)).toBe(newer)
  })
})

describe('runUpgrade', () => {
  it('installs a newer latest and records it', async () => {
    const w = world()
    const result = await runUpgrade(UNPINNED, w.deps)
    expect(result).toEqual({ from: '1.20.0', to: '1.21.0', update_available: true, updated: true })
    expect(w.log).toEqual(['download 1.21.0', 'stage', `probe ${STAGED}`, `commit ${STAGED}`])
    expect(w.recorded).toEqual(['1.21.0'])
  })

  it('downloads nothing on --check', async () => {
    const w = world()
    const result = await runUpgrade({ check: true }, w.deps)
    expect(result).toEqual({ from: '1.20.0', to: '1.21.0', update_available: true, updated: false })
    expect(w.log).toEqual([])
    expect(w.recorded).toEqual(['1.21.0'])
  })

  it('leaves a current build alone', async () => {
    const w = world({ current: '1.21.0' })
    expect((await runUpgrade(UNPINNED, w.deps)).updated).toBe(false)
    expect(w.log).toEqual([])
  })

  it('does not move to an older latest unless pinned', async () => {
    const w = world({ current: '1.22.0' })
    expect((await runUpgrade(UNPINNED, w.deps)).updated).toBe(false)
    expect(w.log).toEqual([])
  })

  it.each(['1.20.0', '1.19.0'])('installs a pinned %s even when not newer', async (version) => {
    const w = world({ published: { [version]: GOOD_SHA } })
    const result = await runUpgrade({ version, check: false }, w.deps)
    expect(result).toMatchObject({ to: version, update_available: false, updated: true })
    expect(w.log).toContain(`commit ${STAGED}`)
    expect(w.recorded).toEqual([])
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

  it('discards the staged file when the swap fails', async () => {
    const w = world({ commitFails: true })
    await expect(runUpgrade(UNPINNED, w.deps)).rejects.toThrow('rename failed')
    expect(w.log.at(-1)).toBe(`discard ${STAGED}`)
  })

  it('reports a latest release without a build as not yet available', async () => {
    const w = world({ published: {} })
    await expect(runUpgrade(UNPINNED, w.deps)).rejects.toMatchObject({
      code: ErrorCode.UpgradeUnavailable,
    })
  })

  it('reports an unknown pin as a bad flag', async () => {
    const w = world({ published: {} })
    await expect(runUpgrade({ version: '9.9.9', check: false }, w.deps)).rejects.toMatchObject({
      code: ErrorCode.UsageInvalidFlag,
    })
    expect(w.log).toEqual([])
  })
})
