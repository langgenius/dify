import type { TestWorld } from '@test/fixtures/kernel'
import { readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { testContext } from '@test/fixtures/kernel'
import { afterEach, expect, it } from 'vite-plus/test'
import { catalog, parseCatalog } from '@/plugins/catalog'
import { commands } from '@/plugins/commands'

const worlds: TestWorld[] = []
async function world(argv: string[]) {
  const w = await testContext({ login: true, argv })
  worlds.push(w)
  return w
}
afterEach(async () => {
  for (const w of worlds.splice(0)) await w.stop()
})

it('fills the pin, validates, sends the fingerprint and prints a list with the server hint', async () => {
  const w = await world(['get', 'console_app', '--input', '{"limit":1}'])
  expect(await (await w.ctx.get(commands)).run()).toBe(0)
  expect(w.mock.lastRequest?.path).toBe('/openapi/v1/apps?limit=1&workspace_id=ws-1')
  expect(w.mock.lastRequest?.headers['x-dify-catalog']).toHaveLength(64)
  expect(JSON.parse(w.io.outBuf()).hints[0]).toMatchObject({
    op: 'get.console_app',
    input: { workspace_id: 'ws-1', limit: 1, page: 2 },
  })
})

it('rejects invalid input with details and the schema, exit 2, before any op request', async () => {
  const w = await world(['describe', 'console_app', '--input', '{}'])
  await expect((await w.ctx.get(commands)).run()).rejects.toMatchObject({
    code: 'input_invalid',
    details: [{ type: 'required', loc: ['app_id'] }],
    schema: expect.objectContaining({ type: 'object' }),
  })
  expect(w.mock.requestCount).toBe(1) // only the first-run catalog fetch
})

it('refuses --stream on a non-sse op, exit 2', async () => {
  const w = await world(['describe', 'console_app', '--input', '{"app_id":"app-1"}', '--stream'])
  await expect((await w.ctx.get(commands)).run()).rejects.toMatchObject({
    code: 'usage_invalid_flag',
    message: expect.stringContaining('--stream'),
  })
})

it('refuses --only without --stream, exit 2, before any op request', async () => {
  const w = await world([
    'run',
    'console_app',
    'workflow',
    '--input',
    '{"app_id":"app-2","inputs":{}}',
    '--only',
    'workflow_finished',
  ])
  await expect((await w.ctx.get(commands)).run()).rejects.toMatchObject({
    code: 'usage_invalid_flag',
    message: '--only requires --stream',
  })
  expect(w.mock.requestCount).toBe(1) // only the first-run catalog fetch
})

it('warns once on stderr for a deprecated op and still runs it', async () => {
  const w = await world([
    'legacy_run',
    'console_app',
    '--input',
    '{"app_id":"app-1","inputs":{},"query":"hi"}',
  ])
  expect(await (await w.ctx.get(commands)).run()).toBe(0)
  expect(w.io.errBuf().trim()).toBe('deprecated: legacy_run.console_app')
  expect(JSON.parse(w.io.outBuf())).toMatchObject({
    status: 'ended',
    text: { answer: 'echo: hi' },
  })
})

it('folds a per-mode run and copies the reply hint', async () => {
  const w = await world([
    'run',
    'console_app',
    'chat',
    '--input',
    '{"app_id":"app-1","inputs":{},"query":"hi"}',
  ])
  expect(await (await w.ctx.get(commands)).run()).toBe(0)
  expect(JSON.parse(w.io.outBuf())).toMatchObject({
    status: 'ended',
    text: { answer: 'echo: hi' },
    conversation_id: 'conv-1',
    hints: [{ op: 'run.console_app.chat', input: { conversation_id: 'conv-1', query: null } }],
  })
})

it('streams with --stream --only', async () => {
  const w = await world([
    'run',
    'console_app',
    'workflow',
    '--input',
    '{"app_id":"app-2","inputs":{}}',
    '--stream',
    '--only',
    'workflow_finished',
  ])
  await (await w.ctx.get(commands)).run()
  const lines = w.io
    .outBuf()
    .trim()
    .split('\n')
    .map((l) => JSON.parse(l))
  expect(lines).toHaveLength(1)
  expect(lines[0].event).toBe('workflow_finished')
})

it('sends multipart when files are given', async () => {
  const seed = await testContext({ login: true })
  worlds.push(seed)
  const tmp = join(seed.dir, 'r.pdf')
  writeFileSync(tmp, 'pdf')
  const w = await testContext({
    login: true,
    argv: [
      'run',
      'console_app',
      'workflow',
      '--input',
      JSON.stringify({ app_id: 'app-2', inputs: {}, files: { doc: tmp } }),
    ],
    reuseDirOf: seed,
  })
  worlds.push(w)
  await (await w.ctx.get(commands)).run()
  expect(w.mock.lastRequest?.contentType).toMatch(/^multipart\/form-data/)
  expect(w.mock.lastRunParts?.['files[doc]']).toHaveLength(1)
})

it('a paused run is exit 0 with status suspended and the server hints', async () => {
  const w = await world([
    'run',
    'console_app',
    'workflow',
    '--input',
    '{"app_id":"app-2","inputs":{}}',
  ])
  w.mock.setScenario('hitl-pause')
  expect(await (await w.ctx.get(commands)).run()).toBe(0)
  expect(JSON.parse(w.io.outBuf())).toMatchObject({
    status: 'suspended',
    run_id: 'wf-run-hitl-1',
    hints: [{ op: 'submit.run.form', input: { form_token: 'ft-hitl-1', action: 'submit' } }],
  })
})

it('a form submit prints the hint to follow the run', async () => {
  const w = await world([
    'submit',
    'run',
    'form',
    '--input',
    '{"app_id":"app-2","form_token":"ft-hitl-1","action":"submit","inputs":{"name":"Bob"}}',
  ])
  expect(await (await w.ctx.get(commands)).run()).toBe(0)
  expect(JSON.parse(w.io.outBuf()).hints).toEqual([
    expect.objectContaining({
      op: 'get.run.event',
      input: { app_id: 'app-2', run_id: 'wf-run-hitl-1', continue_on_pause: false },
    }),
  ])
})

async function cacheKind(w: TestWorld, id: string, kind: string) {
  const fixture = parseCatalog(readFileSync(join(__dirname, '../../test/fixtures/catalog.json')))
  const ops = { ...fixture.ops, [id]: { ...fixture.ops[id], kind } }
  await (await w.ctx.get(catalog)).replace(new TextEncoder().encode(JSON.stringify({ ops })))
}

// spec: cli-operation-output/render-after-catalog-refresh
it('folds the retried chat response when the cached operation expected JSON', async () => {
  const w = await world([
    'run',
    'console_app',
    'chat',
    '--input',
    '{"app_id":"app-1","inputs":{},"query":"hi"}',
  ])
  await cacheKind(w, 'run.console_app.chat', 'object')

  expect(await (await w.ctx.get(commands)).run()).toBe(0)
  expect(w.mock.requestCount).toBe(3) // stale request, catalog, retry
  expect(JSON.parse(w.io.outBuf())).toMatchObject({ status: 'ended', text: { answer: 'echo: hi' } })
  expect(w.ctx.deferred).toHaveLength(1)
})

// spec: cli-operation-output/render-after-catalog-refresh
it('prints the retried JSON response when the cached operation expected a stream', async () => {
  const w = await world(['describe', 'account'])
  await cacheKind(w, 'describe.account', 'sse')

  expect(await (await w.ctx.get(commands)).run()).toBe(0)
  expect(w.mock.requestCount).toBe(3)
  expect(JSON.parse(w.io.outBuf())).toMatchObject({ subject_type: 'account' })
})

// spec: cli-operation-output/render-after-catalog-refresh
it('rejects a stale stream flag before retrying an operation that now returns JSON', async () => {
  const w = await world(['describe', 'account', '--stream'])
  await cacheKind(w, 'describe.account', 'sse')

  await expect((await w.ctx.get(commands)).run()).rejects.toMatchObject({
    code: 'usage_invalid_flag',
  })
  expect(w.mock.requestCount).toBe(2)
  expect(w.io.outBuf()).toBe('')
})

it('a stale catalog is refreshed once and the op is retried', async () => {
  const w = await world(['help'])
  await (await w.ctx.get(commands)).run()
  w.mock.setScenario('catalog-changed')
  const w2 = await testContext({
    login: true,
    argv: ['ping', 'workspace', '--input', '{"workspace_id":"ws-1"}'],
    reuseDirOf: w,
  })
  worlds.push(w2)
  expect(await (await w2.ctx.get(commands)).run()).toBe(0)
})

it('a stream that dies mid-run folds as incomplete, exit 0, with one stderr notice', async () => {
  const w = await world([
    'run',
    'console_app',
    'chat',
    '--input',
    '{"app_id":"app-1","inputs":{},"query":"hi"}',
  ])
  w.mock.setScenario('broken-stream')
  expect(await (await w.ctx.get(commands)).run()).toBe(0)
  expect(JSON.parse(w.io.outBuf())).toMatchObject({
    status: 'incomplete',
    text: { answer: 'partial' },
  })
  expect(w.io.errBuf().trim().split('\n')).toHaveLength(1)
  expect(w.io.errBuf()).toMatch(/^stream ended early: /)
})

it('registers the stream abort as a deferred cleanup', async () => {
  const w = await world([
    'run',
    'console_app',
    'workflow',
    '--input',
    '{"app_id":"app-2","inputs":{}}',
  ])
  await (await w.ctx.get(commands)).run()
  expect(w.ctx.deferred).toHaveLength(1)
})
