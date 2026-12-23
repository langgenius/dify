import type { TestWorld } from '@test/fixtures/kernel'
import type { ReleaseHost } from '@test/fixtures/release-host'
import type { BinaryService } from '@/plugins/binary'
import { createHash } from 'node:crypto'
import { chmod, readdir, readFile, writeFile } from 'node:fs/promises'
import { join } from 'node:path'
import { testContext } from '@test/fixtures/kernel'
import { redirect, startReleaseHost, text } from '@test/fixtures/release-host'
import { afterEach, beforeEach, expect, it, vi } from 'vite-plus/test'
import { main } from '@/main'
import { binary } from '@/plugins/binary'
import { ENV } from '@/plugins/env'
import { assetName, checksumsName, RELEASE_BASE_ENV, releaseTarget } from '@/upgrade/github'

// The published builds are plain text, so the start check cannot really run them.
const check = vi.hoisted(() => ({ fails: false }))
vi.mock('@/sys', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/sys')>()),
  runFile: async () => {
    if (check.fails) throw new Error('exit 1')
  },
}))

const NEW_BUILD = 'difyctl 1.21.0'
const DEAD_PID = 2 ** 31 - 1 // above every system's highest pid
// What an upgrade killed mid-download leaves on this platform.
const LEFTOVER = `.difyctl.upgrade.${DEAD_PID}${process.platform === 'win32' ? '.exe' : ''}`
const target = releaseTarget(process.platform, process.arch)

let host: ReleaseHost
let w: TestWorld
let installed: string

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
  opts: Readonly<{
    leftover?: boolean
    self?: Partial<BinaryService>
    vars?: Record<string, string>
  }> = {},
) {
  w = await testContext({ login: false })
  for (const [name, value] of Object.entries(opts.vars ?? {})) vi.stubEnv(name, value)
  installed = join(w.dir, 'difyctl')
  const self: BinaryService = {
    version: '1.20.0',
    channel: 'stable',
    compiled: true,
    path: installed,
    followsStable: true,
    start: () => {},
    ...opts.self,
  }
  await writeFile(installed, 'difyctl 1.20.0')
  await chmod(installed, 0o755)
  if (opts.leftover === true) await writeFile(join(w.dir, LEFTOVER), 'old')
  const code = await main(argv, [...w.overrides, [binary, self]])
  const out = w.io.outBuf()
  return { code, body: out === '' ? undefined : JSON.parse(out), err: w.io.errBuf() }
}

beforeEach(async () => {
  check.fails = false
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
    path: installed,
  })
  expect(await readFile(installed, 'utf8')).toBe(NEW_BUILD)
  expect(err).toMatch(/install skills/)
})

it('--dry-run reports without downloading or writing anything', async () => {
  const { code, body } = await run(['upgrade', '--dry-run'], { leftover: true })
  expect(code).toBe(0)
  expect(body).toMatchObject({ to: '1.21.0', update_available: true, updated: false })
  expect(host.seen).toHaveLength(2)
  expect(await readFile(installed, 'utf8')).toBe('difyctl 1.20.0')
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

it('keeps the installed binary when the new one does not start', async () => {
  check.fails = true
  const { code, err } = await run(['upgrade'])
  expect(code).toBe(1)
  expect(errorCode(err)).toBe('upgrade_integrity')
  expect(err).toContain('did not start: exit 1')
  expect(await readFile(installed, 'utf8')).toBe('difyctl 1.20.0')
  expect(await readdir(w.dir)).toEqual(['difyctl'])
})

it.each([
  ['a malformed server', { [ENV.Server]: 'not a url' }],
  ['a token without a server', { [ENV.Token]: 'dfoa_env' }],
])('installs with %s in the environment', async (_name, vars) => {
  const { code } = await run(['upgrade'], { vars })
  expect(code).toBe(0)
})

it('refuses a build run from source', async () => {
  const self = { compiled: false, followsStable: false }
  const { code, err } = await run(['upgrade', '--dry-run'], { self })
  expect(code).toBe(1)
  expect(errorCode(err)).toBe('upgrade_unavailable')
  expect(host.seen).toHaveLength(0)
})

it('refuses an unpinned upgrade of a non-stable build but installs a pin', async () => {
  const self = { channel: 'edge', followsStable: false } as const
  const refused = await run(['upgrade'], { self })
  expect(refused.code).toBe(1)
  expect(errorCode(refused.err)).toBe('upgrade_unavailable')
  await w.stop()
  const pinned = await run(['upgrade', '1.21.0'], { self })
  expect(pinned.code).toBe(0)
})
