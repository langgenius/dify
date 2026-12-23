// bun --preload ./test/setup.ts scripts/upgrade-e2e.ts — build an old and a new real
// binary for this machine, serve them from a loopback release host, and drive
// `difyctl upgrade` and the update notice end to end. Run by the CLI Tests workflow.
// The preload defines the build globals src/version/info.ts reads.
import type { Route } from '../test/fixtures/release-host'
import { spawn, spawnSync } from 'node:child_process'
import { createHash } from 'node:crypto'
import {
  chmodSync,
  copyFileSync,
  existsSync,
  mkdirSync,
  mkdtempSync,
  readdirSync,
  readFileSync,
  rmSync,
} from 'node:fs'
import { tmpdir } from 'node:os'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import pkg from '../package.json'
import { ENV } from '../src/plugins/env'
import { UPGRADE_STATE_FILE } from '../src/plugins/upgrade-notice'
import { assetName, checksumsName, RELEASE_BASE_ENV, releaseTarget } from '../src/upgrade/github'
import { redirect, startReleaseHost, text } from '../test/fixtures/release-host'

const OLD = '1.0.0'
const NEW = '1.0.1'
const TAMPERED = '1.0.2'
const NOTICE_WAIT_MS = 15_000
const POLL_MS = 200

const cliRoot = dirname(dirname(fileURLToPath(import.meta.url)))
const repoRoot = dirname(cliRoot)
const isWindows = process.platform === 'win32'
const target = releaseTarget(process.platform, process.arch)
const bunTarget = pkg.difyctl.release.targets.find((t) => t.id === target.id)?.bunTarget
if (bunTarget === undefined) throw new Error(`no bun target for ${target.id}`)

const work = mkdtempSync(join(tmpdir(), 'difyctl-upgrade-e2e-'))
const builds = join(work, 'builds')
const installDir = join(work, 'bin')
const installed = join(installDir, isWindows ? 'difyctl.exe' : 'difyctl')
const configDir = join(work, 'config')

function build(version: string): string {
  const out = join(builds, assetName(version, target))
  const defines = {
    __DIFYCTL_VERSION__: JSON.stringify(version),
    __DIFYCTL_CHANNEL__: JSON.stringify('stable'),
    __DIFYCTL_COMMIT__: JSON.stringify('e2e'),
    __DIFYCTL_BUILD_DATE__: JSON.stringify(new Date().toISOString()),
    __DIFYCTL_COMPILED__: 'true',
  }
  const args = ['build', 'cli/bin/run.ts', '--asset', 'skills/difyctl', '--compile']
  args.push(`--target=${bunTarget}`, `--outfile=${out}`)
  for (const [name, value] of Object.entries(defines)) args.push('--define', `${name}=${value}`)
  const result = spawnSync('bun', args, { cwd: repoRoot, encoding: 'utf8' })
  if (result.status !== 0) throw new Error(`bun build ${version} failed:\n${result.stderr}`)
  return out
}

function sha256(file: string): string {
  return createHash('sha256').update(readFileSync(file)).digest('hex')
}

function bytes(file: string): Route {
  return (res) => {
    res.writeHead(200, { 'content-type': 'application/octet-stream' })
    res.end(readFileSync(file))
  }
}

type Run = Readonly<{ code: number; out: string; err: string }>

// Async, so this process's release host can answer while the binary runs.
function difyctl(args: readonly string[], extra: NodeJS.ProcessEnv = {}): Promise<Run> {
  const env: NodeJS.ProcessEnv = { ...process.env, [ENV.ConfigDir]: configDir, ...extra }
  for (const name of [ENV.Server, ENV.Token, ENV.WorkspaceId, ENV.Output, ENV.NoUpdateNotifier])
    if (!(name in extra)) delete env[name]
  const child = spawn(installed, args, { env })
  let out = ''
  let err = ''
  child.stdout.on('data', (chunk) => (out += chunk))
  child.stderr.on('data', (chunk) => (err += chunk))
  return new Promise((resolve, reject) => {
    child.once('error', reject)
    child.once('close', (code) => resolve({ code: code ?? -1, out, err }))
  })
}

function json(run: Run): Record<string, unknown> {
  if (run.code !== 0) throw new Error(`exit ${run.code}: ${run.err}`)
  return JSON.parse(run.out)
}

function errorCode(run: Run): string {
  return JSON.parse(run.err.slice(run.err.indexOf('{'))).error.code
}

async function installedVersion(): Promise<string> {
  return (json(await difyctl(['version'])).client as { version: string }).version
}

function expectEqual(actual: unknown, expected: unknown, what: string): void {
  if (JSON.stringify(actual) !== JSON.stringify(expected))
    throw new Error(`${what}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`)
}

function configFiles(): string[] {
  return existsSync(configDir) ? readdirSync(configDir) : []
}

async function waitForLatest(): Promise<void> {
  const file = join(configDir, UPGRADE_STATE_FILE)
  const deadline = Date.now() + NOTICE_WAIT_MS
  while (Date.now() < deadline) {
    if (existsSync(file) && readFileSync(file, 'utf8').includes('latest:')) return
    await new Promise((resolve) => setTimeout(resolve, POLL_MS))
  }
  throw new Error(`the background refresh did not record the latest release in ${file}`)
}

type Check = { name: string; run: () => void | Promise<void> }

const CHECKS: Check[] = [
  {
    name: '--dry-run reports the newer release and writes nothing',
    run: async () => {
      const before = readdirSync(installDir)
      const body = json(await difyctl(['upgrade', '--dry-run']))
      expectEqual([body.to, body.update_available, body.updated], [NEW, true, false], 'result')
      expectEqual(readdirSync(installDir), before, 'install folder')
      expectEqual(configFiles(), [], 'config folder')
    },
  },
  {
    name: 'the notice appears after the background refresh, and the opt-out silences it',
    run: async () => {
      const line = `difyctl ${NEW} is available`
      await difyctl(['version'], { [ENV.Output]: 'text' })
      await waitForLatest()
      const shown = await difyctl(['version'], { [ENV.Output]: 'text' })
      if (!shown.err.includes(line)) throw new Error(`no notice on stderr: ${shown.err}`)
      const silenced = await difyctl(['version'], {
        [ENV.Output]: 'text',
        [ENV.NoUpdateNotifier]: '1',
      })
      if (silenced.err.includes(line)) throw new Error('the opt-out did not silence the notice')
    },
  },
  {
    name: 'upgrade installs the latest release and it runs',
    run: async () => {
      const body = json(await difyctl(['upgrade']))
      expectEqual([body.from, body.to, body.updated], [OLD, NEW, true], 'result')
      expectEqual(await installedVersion(), NEW, 'installed version')
    },
  },
  {
    name: 'upgrade on the latest release changes nothing',
    run: async () => expectEqual(json(await difyctl(['upgrade'])).updated, false, 'updated'),
  },
  {
    name: 'a named older version installs',
    run: async () => {
      expectEqual(json(await difyctl(['upgrade', OLD])).updated, true, 'updated')
      expectEqual(await installedVersion(), OLD, 'installed version')
    },
  },
  {
    name: 'a checksum mismatch fails upgrade_integrity and keeps the binary',
    run: async () => {
      const run = await difyctl(['upgrade', TAMPERED])
      expectEqual([run.code, errorCode(run)], [1, 'upgrade_integrity'], 'failure')
      expectEqual(await installedVersion(), OLD, 'installed version')
    },
  },
  ...(isWindows
    ? []
    : [
        {
          name: 'a folder the user cannot write fails upgrade_unavailable',
          run: async () => {
            chmodSync(installDir, 0o555)
            try {
              const run = await difyctl(['upgrade', NEW])
              expectEqual([run.code, errorCode(run)], [1, 'upgrade_unavailable'], 'failure')
            } finally {
              chmodSync(installDir, 0o755)
            }
            expectEqual(await installedVersion(), OLD, 'installed version')
          },
        },
      ]),
]

async function setUp(): Promise<() => Promise<void>> {
  mkdirSync(installDir, { recursive: true })
  const old = build(OLD)
  copyFileSync(old, installed)
  const fresh = build(NEW)
  const host = await startReleaseHost()
  const publish = (version: string, file: string, sha = sha256(file)) => {
    const at = `/releases/download/${version}`
    host.routes.set(`${at}/${assetName(version, target)}`, bytes(file))
    host.routes.set(
      `${at}/${checksumsName(version)}`,
      text(`${sha}  ${assetName(version, target)}\n`),
    )
  }
  publish(OLD, old)
  publish(NEW, fresh)
  publish(TAMPERED, fresh, '0'.repeat(64))
  host.routes.set('/releases/latest', redirect(`/releases/tag/${NEW}`))
  process.env[RELEASE_BASE_ENV] = host.url
  return host.stop
}

const stop = await setUp()
let failed = 0
for (const c of CHECKS) {
  try {
    await c.run()
    console.log(`[x] ${c.name}`)
  } catch (err) {
    failed++
    console.log(`[ ] ${c.name} — ${(err as Error).message}`)
  }
}
await stop()
// On Windows the background refresh may still hold a file open; the OS temp cleanup gets it.
try {
  rmSync(work, { recursive: true, force: true })
} catch {}
console.log(`\n${CHECKS.length - failed}/${CHECKS.length} checks passed`)
process.exit(failed > 0 ? 1 : 0)
