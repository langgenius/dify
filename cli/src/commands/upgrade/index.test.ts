import type { TestWorld } from '@test/fixtures/kernel'
import type { ReleaseHost } from '@test/fixtures/release-host'
import { createHash } from 'node:crypto'
import { chmod, readdir, readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { testContext } from '@test/fixtures/kernel'
import { redirect, startReleaseHost, text } from '@test/fixtures/release-host'
import { afterEach, beforeEach, expect, it, vi } from 'vite-plus/test'
import { main } from '@/main'
import { ENV } from '@/plugins/env'
import { NO_NOTICE_ENV } from '@/plugins/upgrade-notice'
import { assetName, checksumsName, RELEASE_BASE_ENV, releaseTarget } from '@/upgrade/github'

const fake = vi.hoisted(() => ({
  compiled: true,
  execPath: '',
  probeEnvs: [] as NodeJS.ProcessEnv[],
  probeFails: false,
}))
vi.mock('@/sys', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/sys')>()),
  isCompiledBinary: () => fake.compiled,
  execPath: () => fake.execPath,
  runFile: async (_path: string, _args: readonly string[], opts: { env: NodeJS.ProcessEnv }) => {
    fake.probeEnvs.push(opts.env)
    if (fake.probeFails) throw new Error('exit 1')
  },
}))

const info = vi.hoisted(() => ({
  version: '1.20.0',
  commit: '0000000',
  buildDate: '1970-01-01T00:00:00.000Z',
  channel: 'stable',
}))
vi.mock('@/version/info', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/version/info')>()),
  versionInfo: info,
}))

const disk = vi.hoisted(() => ({ rmFails: false }))
vi.mock('node:fs/promises', async (importOriginal) => {
  const real = await importOriginal<typeof import('node:fs/promises')>()
  const busy = () => Object.assign(new Error('EBUSY: resource busy or locked'), { code: 'EBUSY' })
  return {
    ...real,
    rm: async (...args: Parameters<typeof real.rm>) => {
      if (disk.rmFails) throw busy()
      return real.rm(...args)
    },
  }
})

const NEW_BUILD = 'difyctl 1.21.0'
const DEAD_PID = 2 ** 31 - 1 // above every system's highest pid
// What an upgrade killed mid-download leaves on this platform.
const LEFTOVER = `.difyctl.upgrade.${DEAD_PID}${process.platform === 'win32' ? '.exe' : ''}`
const target = releaseTarget(process.platform, process.arch)

let host: ReleaseHost
let w: TestWorld

function publish(version: string, bytes: string): void {
  const name = assetName(version, target)
  const sha = createHash('sha256').update(bytes).digest('hex')
  host.routes.set(
    `/releases/download/${version}/${checksumsName(version)}`,
    text(`${sha}  ${name}\n`),
  )
  host.routes.set(`/releases/download/${version}/${name}`, text(bytes))
}

// Notices come before the envelope on stderr.
function errorCode(err: string): string {
  return JSON.parse(err.slice(err.indexOf('{'))).error.code
}

async function run(
  argv: readonly string[],
  opts: { env?: boolean; leftover?: boolean; rmFails?: boolean } = {},
) {
  w = await testContext({ login: false, env: opts.env })
  fake.execPath = join(w.dir, 'difyctl')
  await writeFile(fake.execPath, 'difyctl 1.20.0')
  await chmod(fake.execPath, 0o755)
  if (opts.leftover === true) await writeFile(join(w.dir, LEFTOVER), 'old')
  disk.rmFails = opts.rmFails === true
  const code = await main(argv, w.overrides)
  disk.rmFails = false
  const out = w.io.outBuf()
  return { code, body: out === '' ? undefined : JSON.parse(out), err: w.io.errBuf() }
}

beforeEach(async () => {
  Object.assign(fake, { compiled: true, probeEnvs: [], probeFails: false })
  info.channel = 'stable'
  host = await startReleaseHost()
  host.routes.set('/releases/latest', redirect('/releases/tag/1.21.0'))
  publish('1.21.0', NEW_BUILD)
  vi.stubEnv(RELEASE_BASE_ENV, host.url)
})

afterEach(async () => {
  vi.unstubAllEnvs()
  await w.stop()
  await host.stop()
})

it('installs the latest release logged out and reports it', async () => {
  const { code, body, err } = await run(['upgrade'])
  expect(code).toBe(0)
  expect(body).toEqual({
    from: '1.20.0',
    to: '1.21.0',
    update_available: true,
    updated: true,
    path: fake.execPath,
  })
  expect(await readFile(fake.execPath, 'utf8')).toBe(NEW_BUILD)
  expect(err).toMatch(/install skills/)
})

it('--dry-run reports without downloading or writing anything', async () => {
  const { code, body } = await run(['upgrade', '--dry-run'], { leftover: true })
  expect(code).toBe(0)
  expect(body).toMatchObject({ to: '1.21.0', update_available: true, updated: false })
  expect(host.seen).toHaveLength(2)
  expect(await readFile(fake.execPath, 'utf8')).toBe('difyctl 1.20.0')
  expect((await readdir(w.dir)).sort()).toEqual([LEFTOVER, 'difyctl'])
})

it('leaves the folder alone when there is nothing to install', async () => {
  host.routes.set('/releases/latest', redirect('/releases/tag/1.20.0'))
  publish('1.20.0', 'difyctl 1.20.0')
  const { body } = await run(['upgrade'], { leftover: true })
  expect(body).toMatchObject({ updated: false })
  expect((await readdir(w.dir)).sort()).toEqual([LEFTOVER, 'difyctl'])
})

// On Windows the install itself leaves a new .difyctl.old.<pid>.exe for the next run.
it('removes an earlier leftover, not the binary, when it installs', async () => {
  await run(['upgrade'], { leftover: true })
  const files = await readdir(w.dir)
  expect(files).not.toContain(LEFTOVER)
  expect(files).toContain('difyctl')
})

it('starts the new binary without a Dify server, token, the real config dir or its own update check', async () => {
  await run(['upgrade'], { env: true })
  expect(fake.probeEnvs).toHaveLength(1)
  const probeEnv = fake.probeEnvs[0] as NodeJS.ProcessEnv
  expect(probeEnv[ENV.Server]).toBeUndefined()
  expect(probeEnv[ENV.Token]).toBeUndefined()
  expect(probeEnv[ENV.ConfigDir]).not.toBe(w.dir)
  expect(probeEnv[NO_NOTICE_ENV]).toBeTruthy()
})

it('installs even when none of its temp files can be removed', async () => {
  const { code, body } = await run(['upgrade'], { leftover: true, rmFails: true })
  expect(code).toBe(0)
  expect(body).toMatchObject({ updated: true })
  expect(await readFile(fake.execPath, 'utf8')).toBe(NEW_BUILD)
})

it('reports why an upgrade failed, not the staged file it cannot remove', async () => {
  fake.probeFails = true
  const { code, err } = await run(['upgrade'], { rmFails: true })
  expect(code).toBe(1)
  expect(errorCode(err)).toBe('upgrade_integrity')
  expect(err).toContain('did not start: exit 1')
})

it('refuses a build run from source', async () => {
  fake.compiled = false
  const { code, err } = await run(['upgrade', '--dry-run'])
  expect(code).toBe(1)
  expect(errorCode(err)).toBe('upgrade_unavailable')
  expect(host.seen).toHaveLength(0)
})

it('refuses an unpinned upgrade of a non-stable build but installs a pin', async () => {
  info.channel = 'edge'
  const refused = await run(['upgrade'])
  expect(refused.code).toBe(1)
  expect(errorCode(refused.err)).toBe('upgrade_unavailable')
  await w.stop()
  const pinned = await run(['upgrade', '1.21.0'])
  expect(pinned.code).toBe(0)
})
