import type { ReleaseHost, Route } from '@test/fixtures/release-host'
import type { ReleaseTarget } from './github'
import { execFileSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { redirect, startReleaseHost, text } from '@test/fixtures/release-host'
import { afterEach, beforeEach, describe, expect, it } from 'vite-plus/test'
import pkg from '@/../package.json'
import { ErrorCode } from '@/errors/codes'
import { assetName, checksumsName, githubReleases, releaseTarget } from './github'

const NAMING_SCRIPT = fileURLToPath(new URL('../../scripts/release-naming.mjs', import.meta.url))
const TARGET: ReleaseTarget = { id: 'linux-x64', exe: false }
const SHA = 'ab'.repeat(32)
const BINARY = 'binary bytes'
const RUNNING = new AbortController().signal

let host: ReleaseHost
let base: string

function publish(version: string, lines: string): void {
  host.routes.set(`/releases/download/${version}/${checksumsName(version)}`, text(lines))
  host.routes.set(`/releases/download/${version}/${assetName(version, TARGET)}`, text(BINARY))
}

function sumsFor(version: string): string {
  const other = assetName(version, { id: 'darwin-arm64', exe: false })
  return `${SHA}  ${assetName(version, TARGET)}\n${'cd'.repeat(32)}  ${other}\n`
}

beforeEach(async () => {
  host = await startReleaseHost()
  base = host.url
})

afterEach(async () => {
  await host.stop()
})

describe('release', () => {
  it('reads the latest version from the redirect and its sha256 from the checksums file', async () => {
    host.routes.set('/releases/latest', redirect(`${base}/releases/tag/1.21.0`))
    publish('1.21.0', sumsFor('1.21.0'))
    const source = githubReleases({ base, target: TARGET })
    expect(await source.release(undefined, RUNNING)).toEqual({ version: '1.21.0', sha256: SHA })
  })

  it('is null when the release has no checksums file', async () => {
    host.routes.set('/releases/latest', redirect('/releases/tag/1.21.0'))
    expect(await githubReleases({ base, target: TARGET }).release(undefined, RUNNING)).toBeNull()
  })

  it('is null when the checksums file does not list this target', async () => {
    publish('1.21.0', `${SHA}  ${assetName('1.21.0', { id: 'darwin-arm64', exe: false })}\n`)
    expect(await githubReleases({ base, target: TARGET }).release('1.21.0', RUNNING)).toBeNull()
  })

  it('ignores a malformed line for another target', async () => {
    publish('1.21.0', `${sumsFor('1.21.0')}not a checksum line\n`)
    const source = githubReleases({ base, target: TARGET })
    expect(await source.release('1.21.0', RUNNING)).toEqual({ version: '1.21.0', sha256: SHA })
  })

  it('fails with a clear upgrade_integrity when the line for this target is malformed', async () => {
    publish('1.21.0', `${SHA.slice(1)}  ${assetName('1.21.0', TARGET)}\n`)
    await expect(
      githubReleases({ base, target: TARGET }).release('1.21.0', RUNNING),
    ).rejects.toMatchObject({
      code: ErrorCode.UpgradeIntegrity,
      message: expect.stringContaining(assetName('1.21.0', TARGET)),
      hint: expect.stringContaining('difyctl upgrade <v>'),
    })
  })

  it.each([
    ['a latest redirect that names no version', redirect('/releases')],
    ['a 5xx', text('down', 503)],
  ])('reports %s as a server error', async (_name, route) => {
    host.routes.set('/releases/latest', route)
    await expect(
      githubReleases({ base, target: TARGET }).release(undefined, RUNNING),
    ).rejects.toMatchObject({
      code: ErrorCode.ServerError,
    })
  })

  it('ends a hung request at the timeout', async () => {
    host.routes.set('/releases/latest', () => {})
    const source = githubReleases({ base, target: TARGET, timeoutMs: 50 })
    await expect(source.release(undefined, RUNNING)).rejects.toMatchObject({
      code: ErrorCode.NetworkConnection,
    })
  })
})

async function read(bytes: AsyncIterable<Uint8Array>): Promise<number> {
  let size = 0
  for await (const chunk of bytes) size += chunk.length
  return size
}

// Aborts once the host has the request, then never answers it.
function abortOnRequest(run: AbortController): Route {
  return () => run.abort()
}

describe('Ctrl-C', () => {
  it.each([
    ['the latest release', '/releases/latest'],
    ['the checksums file', `/releases/download/1.21.0/${checksumsName('1.21.0')}`],
  ])('ends a request for %s at once, as an abort', async (_name, path) => {
    const run = new AbortController()
    host.routes.set('/releases/latest', redirect('/releases/tag/1.21.0'))
    host.routes.set(path, abortOnRequest(run))
    await expect(
      githubReleases({ base, target: TARGET }).release(undefined, run.signal),
    ).rejects.toMatchObject({ name: 'AbortError' })
  })

  it('ends a download as an abort, not as a network error', async () => {
    const run = new AbortController()
    const name = assetName('1.21.0', TARGET)
    host.routes.set(`/releases/download/1.21.0/${name}`, abortOnRequest(run))
    const source = githubReleases({ base, target: TARGET })
    await expect(
      read(source.download({ version: '1.21.0', sha256: SHA }, run.signal)),
    ).rejects.toMatchObject({ name: 'AbortError' })
  })
})

describe('download', () => {
  it('reports a connection that drops partway as network_connection with a hint', async () => {
    host.routes.set(`/releases/download/1.21.0/${assetName('1.21.0', TARGET)}`, (res) => {
      res.writeHead(200, { 'content-length': 1000 })
      res.write(BINARY, () => res.destroy())
    })
    const source = githubReleases({ base, target: TARGET })
    await expect(
      read(source.download({ version: '1.21.0', sha256: SHA }, RUNNING)),
    ).rejects.toMatchObject({
      code: ErrorCode.NetworkConnection,
      hint: expect.stringContaining('connection'),
    })
  })

  it('never sends an Authorization header', async () => {
    process.env.GITHUB_TOKEN = 'ghp_secret'
    try {
      host.routes.set('/releases/latest', redirect('/releases/tag/1.21.0'))
      publish('1.21.0', sumsFor('1.21.0'))
      const source = githubReleases({ base, target: TARGET })
      const release = await source.release(undefined, RUNNING)
      await read(source.download(release!, RUNNING))
    } finally {
      delete process.env.GITHUB_TOKEN
    }
    expect(host.seen).toHaveLength(3)
    expect(host.seen.every((headers) => headers.authorization === undefined)).toBe(true)
  })
})

describe('base', () => {
  it('refuses plain http off loopback', () => {
    expect(() => githubReleases({ base: 'http://releases.example.com', target: TARGET })).toThrow(
      expect.objectContaining({ code: ErrorCode.UsageInvalidFlag }),
    )
  })

  it.each(['http://localhost:8000', 'http://[::1]:8000'])('accepts %s', (good) => {
    expect(() => githubReleases({ base: good, target: TARGET })).not.toThrow()
  })
})

describe('names', () => {
  it.each(pkg.difyctl.release.targets.map((target) => target.id))(
    'names the %s asset as release-naming.mjs does',
    (id) => {
      const expected = execFileSync('node', [NAMING_SCRIPT, 'asset', '7.7.7', id], {
        encoding: 'utf8',
      }).trim()
      expect(assetName('7.7.7', releaseTarget(platformOf(id), archOf(id)))).toBe(expected)
    },
  )

  it('names the checksums file as release-naming.mjs does', () => {
    const expected = execFileSync('node', [NAMING_SCRIPT, 'checksums', '7.7.7'], {
      encoding: 'utf8',
    }).trim()
    expect(checksumsName('7.7.7')).toBe(expected)
  })
})

const PLATFORMS: Readonly<Record<string, NodeJS.Platform>> = {
  linux: 'linux',
  darwin: 'darwin',
  windows: 'win32',
}

function platformOf(id: string): NodeJS.Platform {
  return PLATFORMS[id.split('-')[0] as string] as NodeJS.Platform
}

function archOf(id: string): string {
  return id.split('-')[1] as string
}
