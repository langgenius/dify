import type { TestWorld } from '@test/fixtures/kernel'
import type { ReleaseHost } from '@test/fixtures/release-host'
import { readFile, stat } from 'node:fs/promises'
import { join } from 'node:path'
import { testContext } from '@test/fixtures/kernel'
import { redirect, startReleaseHost, text } from '@test/fixtures/release-host'
import { afterEach, beforeEach, expect, it, vi } from 'vite-plus/test'
import { main } from '@/main'
import { UPGRADE_STATE_FILE } from '@/plugins/upgrade-notice'
import { assetName, checksumsName, RELEASE_BASE_ENV, releaseTarget } from '@/upgrade/github'

const target = releaseTarget(process.platform, process.arch)

let host: ReleaseHost
let w: TestWorld

beforeEach(async () => {
  host = await startReleaseHost()
  host.routes.set('/releases/latest', redirect('/releases/tag/1.21.0'))
  vi.stubEnv(RELEASE_BASE_ENV, host.url)
  w = await testContext({ login: false })
})

afterEach(async () => {
  vi.unstubAllEnvs()
  await w.stop()
  await host.stop()
})

it('records the latest release for the update notice', async () => {
  host.routes.set(
    `/releases/download/1.21.0/${checksumsName('1.21.0')}`,
    text(`${'a'.repeat(64)}  ${assetName('1.21.0', target)}\n`),
  )
  expect(await main(['refresh', 'release'], w.overrides)).toBe(0)
  expect(JSON.parse(w.io.outBuf())).toEqual({ latest: '1.21.0' })
  expect(await readFile(join(w.dir, UPGRADE_STATE_FILE), 'utf8')).toContain('latest: 1.21.0')
})

it('records nothing while the latest release has no build', async () => {
  expect(await main(['refresh', 'release'], w.overrides)).toBe(0)
  expect(JSON.parse(w.io.outBuf())).toEqual({ latest: null })
  await expect(stat(join(w.dir, UPGRADE_STATE_FILE))).rejects.toThrow()
})
