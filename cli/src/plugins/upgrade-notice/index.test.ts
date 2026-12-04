import type { UpgradeState } from './index'
import type { ConfigService } from '@/plugins/config'
import type { BufferStreams } from '@/sys/io/streams'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { Context } from '@/kernel/context'
import { argv } from '@/plugins/argv'
import { config } from '@/plugins/config'
import { env } from '@/plugins/env'
import { io, ioService } from '@/plugins/io'
import { output, OutputMode } from '@/plugins/output'
import { bufferStreams } from '@/sys/io/streams'
import {
  CHECK_INTERVAL_MS,
  decide,
  NO_NOTICE_ENV,
  UPGRADE_STATE_FILE,
  upgradeNotice,
} from './index'

const fake = vi.hoisted(() => ({ compiled: true, spawned: [] as (readonly string[])[] }))
vi.mock('@/sys', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/sys')>()),
  isCompiledBinary: () => fake.compiled,
  execPath: () => '/bin/difyctl',
  spawnDetached: (_path: string, args: readonly string[]) => {
    fake.spawned.push(args)
  },
}))

const info = vi.hoisted(() => ({ version: '1.20.0', channel: 'stable' }))
vi.mock('@/version/info', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/version/info')>()),
  versionInfo: info,
}))

const NOW = new Date('2026-12-04T12:00:00.000Z')
const HOUR = 60 * 60 * 1000
const NOTICE = 'difyctl 1.21.0 is available (this is 1.20.0); run "difyctl upgrade"'

function iso(ms: number): string {
  return ago(ms).toISOString()
}

function ago(ms: number): Date {
  return new Date(NOW.getTime() - ms)
}

describe('decide', () => {
  it.each<[string, UpgradeState | null, string | undefined, boolean]>([
    ['newer latest prints', { latest: '1.21.0', checked_at: ago(HOUR) }, NOTICE, false],
    ['equal latest is silent', { latest: '1.20.0', checked_at: ago(HOUR) }, undefined, false],
    ['older latest is silent', { latest: '1.19.0', checked_at: ago(HOUR) }, undefined, false],
    ['no state asks for a check', null, undefined, true],
    [
      'a day-old check is stale',
      { latest: '1.21.0', checked_at: ago(CHECK_INTERVAL_MS) },
      NOTICE,
      true,
    ],
    ['a check in the future is stale', { checked_at: ago(-HOUR) }, undefined, true],
  ])('%s', (_name, state, line, refresh) => {
    expect(decide(state, '1.20.0', NOW)).toEqual({ line, refresh })
  })
})

describe('announce', () => {
  let dir: string
  let streams: BufferStreams
  let configReads: number
  let noticeOn: boolean

  beforeEach(async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(NOW)
    Object.assign(fake, { compiled: true, spawned: [] })
    info.channel = 'stable'
    dir = await mkdtemp(join(tmpdir(), 'difyctl-notice-'))
    streams = bufferStreams()
    configReads = 0
    noticeOn = true
  })

  afterEach(async () => {
    vi.useRealTimers()
    vi.unstubAllEnvs()
    await rm(dir, { recursive: true, force: true })
  })

  const statePath = () => join(dir, UPGRADE_STATE_FILE)

  async function seed(yaml: string): Promise<void> {
    await writeFile(statePath(), yaml)
  }

  function context(opts: { mode?: string; words?: readonly string[] } = {}): Context {
    const configService = {
      doc: async () => {
        configReads += 1
        return { http: { timeout: 30_000 }, upgrade: { notice: noticeOn } }
      },
    } as unknown as ConfigService
    return new Context([
      [argv, opts.words ?? ['version']],
      [env, { configDir: dir, cacheDirSet: false }],
      [config, configService],
      [output, { out: OutputMode.Text, err: opts.mode ?? OutputMode.Text }],
      [io, ioService(streams)],
    ])
  }

  async function announce(ctx = context()): Promise<void> {
    await (await ctx.get(upgradeNotice)).announce()
  }

  it('prints when a newer build is known and the check is fresh', async () => {
    await seed(`latest: 1.21.0\nchecked_at: ${iso(HOUR)}\n`)
    await announce()
    expect(streams.errBuf()).toBe(`${NOTICE}\n`)
    expect(fake.spawned).toEqual([])
  })

  it('is silent in JSON mode without reading any file', async () => {
    await seed(`latest: 1.21.0\n`)
    await announce(context({ mode: OutputMode.Json }))
    expect(streams.errBuf()).toBe('')
    expect(configReads).toBe(0)
    expect(fake.spawned).toEqual([])
  })

  it('is silent when opted out', async () => {
    noticeOn = false
    await seed(`latest: 1.21.0\n`)
    await announce()
    expect(streams.errBuf()).toBe('')
    expect(fake.spawned).toEqual([])
  })

  it.each([
    ['1', false],
    ['', true],
  ])('%j in the opt-out variable keeps the notice on: %s', async (value, on) => {
    vi.stubEnv(NO_NOTICE_ENV, value)
    await seed(`latest: 1.21.0\nchecked_at: ${iso(HOUR)}\n`)
    await announce()
    expect(streams.errBuf()).toBe(on ? `${NOTICE}\n` : '')
  })

  it('is silent during upgrade itself', async () => {
    await seed(`latest: 1.21.0\n`)
    await announce(context({ words: ['--verbose', 'upgrade'] }))
    expect(streams.errBuf()).toBe('')
    expect(fake.spawned).toEqual([])
  })

  it.each([
    ['a non-stable build', () => (info.channel = 'edge')],
    ['a source run', () => (fake.compiled = false)],
  ])('is silent on %s', async (_name, arrange) => {
    arrange()
    await seed(`latest: 1.21.0\n`)
    await announce()
    expect(streams.errBuf()).toBe('')
    expect(fake.spawned).toEqual([])
  })

  it('stamps the check time before starting a stale check', async () => {
    await seed(`latest: 1.21.0\nchecked_at: ${iso(2 * CHECK_INTERVAL_MS)}\n`)
    await announce()
    expect(streams.errBuf()).toBe(`${NOTICE}\n`)
    expect(fake.spawned).toEqual([['refresh', 'release']])
    expect(await readFile(statePath(), 'utf8')).toContain(NOW.toISOString())
  })

  it('treats an unreadable state file as no state', async () => {
    await seed(': not yaml [')
    await announce()
    expect(streams.errBuf()).toBe('')
    expect(fake.spawned).toEqual([['refresh', 'release']])
  })

  it('record keeps the check time and sets the latest version', async () => {
    await seed(`checked_at: ${iso(HOUR)}\n`)
    await (await context().get(upgradeNotice)).record('1.21.0')
    await announce()
    expect(streams.errBuf()).toBe(`${NOTICE}\n`)
    expect(fake.spawned).toEqual([])
  })
})
