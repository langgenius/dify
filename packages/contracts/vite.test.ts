// @vitest-environment node
import { mkdtempSync, rmSync, writeFileSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { createLogger, createServer } from 'vite'
import { expect, it, onTestFinished, vi } from 'vite-plus/test'

const surfaceDocument = (path: string) => ({
  openapi: '3.1.0',
  info: { title: 'API', version: '1' },
  paths: { [path]: { get: { responses: { 204: { description: 'OK' } } } } },
})

const documents = (webPath: string) =>
  JSON.stringify({
    'web-openapi.json': surfaceDocument(webPath),
    'service-openapi.json': surfaceDocument('/service'),
    'openapi-openapi.json': surfaceDocument('/openapi'),
  })

/** A server in a new process; a loaded module keeps its contracts. */
async function startServer(directory: string, mode: string) {
  vi.resetModules()
  const { contracts } = await import('./vite.ts')
  const logger = createLogger('silent')
  const reportError = vi.spyOn(logger, 'error').mockReturnValue()
  const server = await createServer({
    configFile: false,
    mode,
    root: directory,
    customLogger: logger,
    optimizeDeps: { noDiscovery: true },
    plugins: [contracts()],
    server: { port: 0, fs: { strict: false }, watch: { useFsEvents: false } },
  })
  onTestFinished(() => server.close())
  const watcherReady = new Promise((resolve) => server.watcher.once('ready', resolve))
  await server.listen()
  await watcherReady
  const code = async () => {
    server.environments.client.moduleGraph.invalidateAll()
    return (await server.transformRequest('@dify/contracts/api/web/orpc.gen'))?.code
  }
  return { server, reportError, code }
}

it('serves the previous contracts until changed ones are rendered', async () => {
  const directory = mkdtempSync(join(tmpdir(), 'dify-contracts-'))
  const file = join(directory, 'documents.json')
  // The renderer caches by content, so a unique path keeps this test from reusing an earlier run.
  const path = `/pets-${Date.now()}`
  writeFileSync(file, documents(path))
  vi.stubEnv('DIFY_OPENAPI_DOCUMENTS', file)
  onTestFinished(() => {
    vi.unstubAllEnvs()
    rmSync(directory, { recursive: true, force: true })
  })
  // A test run starts with the current contracts.
  const { server, reportError, code } = await startServer(directory, 'test')
  const reload = vi.spyOn(server.ws, 'send')
  expect(await code()).toContain(`"${path}"`)

  writeFileSync(file, documents(`${path}-changed`))
  await new Promise((resolve) => setTimeout(resolve, 200))
  expect(await code()).toContain(`"${path}"`)
  await vi.waitFor(async () => expect(await code()).toContain(`"${path}-changed"`), {
    timeout: 15_000,
  })
  expect(reload).toHaveBeenCalled()

  reload.mockClear()
  writeFileSync(file, 'not JSON')
  await vi.waitFor(() => expect(reportError).toHaveBeenCalled(), { timeout: 15_000 })
  expect(await code()).toContain(`"${path}-changed"`)
  expect(reload).not.toHaveBeenCalled()

  // A development server starts without waiting for schemas that changed while it was off.
  await server.close()
  writeFileSync(file, documents(`${path}-restarted`))
  const restarted = await startServer(directory, 'development')
  expect(await restarted.code()).toContain(`"${path}-changed"`)
  await vi.waitFor(async () => expect(await restarted.code()).toContain(`"${path}-restarted"`), {
    timeout: 15_000,
  })
}, 60_000)
