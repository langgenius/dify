import type { UpgradeState } from './index'
import type { BinaryService } from '@/plugins/binary'
import type { ConfigService } from '@/plugins/config'
import type { BufferStreams } from '@/sys/io/streams'
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vite-plus/test'
import { Context } from '@/kernel/context'
import { argv } from '@/plugins/argv'
import { binary } from '@/plugins/binary'
import { config } from '@/plugins/config'
import { ENV, env } from '@/plugins/env'
import { io, ioService } from '@/plugins/io'
import { output, OutputMode } from '@/plugins/output'
import { bufferStreams } from '@/sys/io/streams'
import { CHECK_INTERVAL_MS, decide, UPGRADE_STATE_FILE, upgradeNotice } from './index'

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
  let followsStable: boolean
  let started: (readonly string[])[]

  beforeEach(async () => {
    vi.useFakeTimers({ toFake: ['Date'] })
    vi.setSystemTime(NOW)
    dir = await mkdtemp(join(tmpdir(), 'difyctl-notice-'))
    streams = bufferStreams()
    configReads = 0
    noticeOn = true
    followsStable = true
    started = []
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
    const self: BinaryService = {
      version: '1.20.0',
      channel: 'stable',
      compiled: true,
      path: '/bin/difyctl',
      followsStable,
      start: (args) => started.push(args),
    }
    return new Context([
      [binary, self],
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
    expect(started).toEqual([])
  })

  it('is silent in JSON mode without reading any file', async () => {
    await seed(`latest: 1.21.0\n`)
    await announce(context({ mode: OutputMode.Json }))
    expect(streams.errBuf()).toBe('')
    expect(configReads).toBe(0)
    expect(started).toEqual([])
  })

  it.each<[string, () => void, boolean]>([
    ['upgrade.notice false turns it off', () => (noticeOn = false), false],
    [
      'a non-empty opt-out variable turns it off',
      () => vi.stubEnv(ENV.NoUpdateNotifier, '1'),
      false,
    ],
    ['an empty opt-out variable leaves it on', () => vi.stubEnv(ENV.NoUpdateNotifier, ''), true],
  ])('%s', async (_name, arrange, on) => {
    arrange()
    await seed(`latest: 1.21.0\n`)
    await announce()
    expect(streams.errBuf()).toBe(on ? `${NOTICE}\n` : '')
    expect(started.length > 0).toBe(on)
  })

  it('is silent during upgrade itself', async () => {
    await seed(`latest: 1.21.0\n`)
    await announce(context({ words: ['--verbose', 'upgrade'] }))
    expect(streams.errBuf()).toBe('')
    expect(started).toEqual([])
  })

  it('is silent on a build that does not follow stable', async () => {
    followsStable = false
    await seed(`latest: 1.21.0\n`)
    await announce()
    expect(streams.errBuf()).toBe('')
    expect(started).toEqual([])
  })

  it('stamps the check time before starting a stale check', async () => {
    await seed(`latest: 1.21.0\nchecked_at: ${iso(2 * CHECK_INTERVAL_MS)}\n`)
    await announce()
    expect(streams.errBuf()).toBe(`${NOTICE}\n`)
    expect(started).toEqual([['refresh', 'release']])
    expect(await readFile(statePath(), 'utf8')).toContain(NOW.toISOString())
  })

  it('treats an unreadable state file as no state', async () => {
    await seed(': not yaml [')
    await announce()
    expect(streams.errBuf()).toBe('')
    expect(started).toEqual([['refresh', 'release']])
  })

  it('record keeps the check time and sets the latest version', async () => {
    await seed(`checked_at: ${iso(HOUR)}\n`)
    await (await context().get(upgradeNotice)).record('1.21.0')
    await announce()
    expect(streams.errBuf()).toBe(`${NOTICE}\n`)
    expect(started).toEqual([])
  })
})
