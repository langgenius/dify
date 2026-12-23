import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { test } from 'node:test'
import { setTimeout as delay } from 'node:timers/promises'
import { pathToFileURL } from 'node:url'
import { build, createLogger, createServer } from 'vite'
import { inspectSource, resolveDocument } from '../dist/tooling/source.js'
import { openapi } from '../dist/tooling/vite.js'
import { rpcProcess } from './rpc.mjs'

const root = resolve(import.meta.dirname, '..')
const compiler = join(root, '../../node_modules/tsrs/bin/tsrs')

function fixture(t) {
  const directory = mkdtempSync(join(root, 'test/.source-'))
  t.after(() => rmSync(directory, { recursive: true, force: true }))
  mkdirSync(join(directory, 'unwatched'))
  const file = join(directory, 'pets.openapi-source')
  const schema = join(directory, 'schema.txt')
  writeFileSync(schema, 'string')
  writeFileSync(
    join(directory, 'export.mjs'),
    `
import { readFileSync, appendFileSync } from 'node:fs';
appendFileSync('unwatched/calls', '1');
console.error('Exporter diagnostic');
console.log(JSON.stringify({openapi:'3.1.0',info:{title:'Pets',version:'1'},paths:{
  '/pets':{get:{'x-source-location':{file:'./backend.py',line:7},responses:{200:{description:'OK',content:{'application/json':{schema:{type:readFileSync('schema.txt','utf8')}}}}}}},
  '/unused':{get:{responses:{204:{description:'OK'}}}}
},components:{schemas:{Pet:{type:readFileSync('schema.txt','utf8')}}}}));
`,
  )
  const content = JSON.stringify({
    command: ['node', 'export.mjs'],
    inputs: ['export.mjs', '*.txt'],
  })
  writeFileSync(file, content)
  const config = {
    compilerOptions: {
      strict: true,
      noEmit: true,
      incremental: true,
      skipLibCheck: true,
      target: 'ES2022',
      module: 'NodeNext',
    },
    contentMappers: [
      {
        package: root,
        extensions: ['.openapi-source'],
        options: { sources: ['./pets.openapi-source'] },
      },
    ],
    include: ['*.ts'],
  }
  writeFileSync(join(directory, 'tsconfig.json'), JSON.stringify(config))
  return { directory, file, content, schema, config }
}

test('command sources stay in memory, cache by backend inputs, and do not cache failed exports', (t) => {
  const { directory, file, content, schema } = fixture(t)
  const before = inspectSource(content, file)
  const first = resolveDocument(content, file)
  assert.equal(
    JSON.parse(first.content).paths['/pets'].get.responses[200].content['application/json'].schema
      .type,
    'string',
  )
  assert(first.dependencies.includes(schema))
  writeFileSync(join(directory, 'unrelated.log'), 'Not an exporter input')
  assert.equal(inspectSource(content, file).identity, before.identity)
  assert.deepEqual(resolveDocument(content, file), first)
  assert.equal(readFileSync(join(directory, 'unwatched/calls'), 'utf8'), '1')
  writeFileSync(schema, 'number')
  assert.notEqual(inspectSource(content, file).identity, before.identity)
  assert.notEqual(resolveDocument(content, file).content, first.content)
  const identity = inspectSource(content, file).identity
  writeFileSync(join(directory, 'new.txt'), 'new source')
  assert.notEqual(inspectSource(content, file).identity, identity)
  writeFileSync(join(directory, 'export.mjs'), "console.error('export failed');process.exit(1);")
  assert.throws(() => resolveDocument(content, file), /export failed/)
  writeFileSync(join(directory, 'export.mjs'), "console.log('not JSON');")
  assert.throws(() => resolveDocument(content, file), /JSON/)
  writeFileSync(join(directory, 'export.mjs'), `console.log(${JSON.stringify(first.content)});`)
  assert.equal(resolveDocument(content, file).content.trim(), first.content.trim())
})

test('a file selected by an environment variable is tracked by path and content', (t) => {
  const { directory, file, content } = fixture(t)
  const descriptor = JSON.stringify({ ...JSON.parse(content), envFiles: ['OPENAPI_TEST_DOCUMENT'] })
  const document = join(directory, 'selected.json')
  t.after(() => delete process.env.OPENAPI_TEST_DOCUMENT)
  const unset = inspectSource(descriptor, file)
  process.env.OPENAPI_TEST_DOCUMENT = document
  writeFileSync(document, '{"version":1}')
  const first = inspectSource(descriptor, file)
  assert.notEqual(first.identity, unset.identity)
  assert(first.dependencies.includes(document))
  writeFileSync(document, '{"version":2}')
  assert.notEqual(inspectSource(descriptor, file).identity, first.identity)
})

test('excluded inputs do not invalidate contracts; optional inputs track creation, edits and removal', (t) => {
  const { directory, file } = fixture(t)
  mkdirSync(join(directory, 'tests'))
  const ignored = join(directory, 'tests/schema.txt')
  writeFileSync(ignored, 'unrelated')
  const content = JSON.stringify({
    command: ['node', 'export.mjs'],
    inputs: ['**/*.txt', 'export.mjs'],
    exclude: ['tests/**'],
    optionalInputs: ['.env'],
  })
  const first = inspectSource(content, file)
  assert(!first.dependencies.includes(ignored))
  writeFileSync(ignored, 'another test')
  assert.equal(inspectSource(content, file).identity, first.identity)
  const env = join(directory, '.env')
  assert(first.dependencies.includes(env))
  writeFileSync(env, 'SETTING=one')
  const created = inspectSource(content, file)
  assert.notEqual(created.identity, first.identity)
  writeFileSync(env, 'SETTING=two')
  assert.notEqual(inspectSource(content, file).identity, created.identity)
  rmSync(env)
  assert.equal(inspectSource(content, file).identity, first.identity)
})

test('TS incremental checks invalidate when backend input changes without touching the descriptor', (t) => {
  const { directory, schema, config } = fixture(t)
  writeFileSync(
    join(directory, 'index.ts'),
    `import { api } from './pets.openapi-source';
import type { Schemas, Inputs, Outputs } from './pets.openapi-source';
const input: Inputs['pets']['get'] = undefined;
const result: string = await api.pets.get(input);
const schema: string = null! as Schemas['Pet'];
const output: string = null! as Outputs['pets']['get'];`,
  )
  const compile = () =>
    spawnSync(process.execPath, [compiler, '--runExternalCode', '-p', directory], {
      encoding: 'utf8',
    })
  const first = compile()
  assert.equal(first.status, 0, first.stdout + first.stderr)
  writeFileSync(schema, 'number')
  const changed = compile()
  assert.notEqual(changed.status, 0)
  assert.match(changed.stdout + changed.stderr, /number.*string/)
  config.contentMappers[0].options.sources = []
  writeFileSync(join(directory, 'tsconfig.json'), JSON.stringify(config))
  const untracked = compile()
  assert.notEqual(untracked.status, 0)
  assert.match(untracked.stdout + untracked.stderr, /options.sources/)
})

test('Node and Vite consume the same command source', async (t) => {
  const { directory } = fixture(t)
  const consumer = join(directory, 'consumer.mjs')
  writeFileSync(
    consumer,
    "import { api } from './pets.openapi-source'; export const load = api.pets.get;",
  )
  const node = spawnSync(
    process.execPath,
    [
      '--import',
      join(root, 'dist/tooling/register.js'),
      '--input-type=module',
      '-e',
      `
import { load } from ${JSON.stringify(pathToFileURL(consumer).href)};
globalThis.fetch = async () => new Response(JSON.stringify('pet'), {headers:{'content-type':'application/json'}});
if (await load(undefined, {client: (await import('@dify/openapi-content-mapper')).createClient({baseUrl:'https://example.com'})}) !== 'pet') throw new Error('Wrong response');
`,
    ],
    { cwd: root, encoding: 'utf8' },
  )
  assert.equal(node.status, 0, node.stderr)
  const bundled = await build({
    configFile: false,
    root: directory,
    logLevel: 'silent',
    plugins: [openapi()],
    build: { write: false, lib: { entry: consumer, formats: ['es'] }, minify: false },
  })
  const code = (Array.isArray(bundled) ? bundled : [bundled])
    .flatMap((output) => output.output)
    .filter((item) => item.type === 'chunk')
    .map((item) => item.code)
    .join('\n')
  assert(code.includes('/pets'))
  assert(!code.includes('/unused'))
  assert(!code.includes('export.mjs'))
})

for (const external of [false, true]) {
  test(`Vite refreshes command sources for input additions and removals (${external ? 'outside' : 'inside'} root)`, async (t) => {
    const { directory, file, content } = fixture(t)
    writeFileSync(file, JSON.stringify({ ...JSON.parse(content), optionalInputs: ['backend.env'] }))
    const exporter = join(directory, 'export.mjs')
    writeFileSync(
      exporter,
      readFileSync(exporter, 'utf8')
        .replace('readFileSync, appendFileSync', 'readFileSync, appendFileSync, existsSync')
        .replace(
          "'/pets':",
          "[existsSync('backend.env') ? '/configured' : existsSync('extra.txt') ? '/animals' : '/pets']:",
        ),
    )
    const frontend = external ? join(directory, 'frontend') : directory
    mkdirSync(frontend, { recursive: true })
    writeFileSync(
      join(frontend, 'entry.ts'),
      `export { api } from '${external ? '..' : '.'}/pets.openapi-source'`,
    )
    const server = await createServer({
      configFile: false,
      root: frontend,
      logLevel: 'silent',
      plugins: [openapi()],
      server: {
        port: 0,
        fs: { allow: [directory] },
        watch: { useFsEvents: false, usePolling: false },
      },
    })
    t.after(() => server.close())
    // New files created during the initial scan are ignored by Chokidar.
    const watcherReady = new Promise((resolve) => server.watcher.once('ready', resolve))
    await server.listen()
    await watcherReady
    await server.transformRequest('/entry.ts')
    const specUrl = external ? `/@fs${file}` : '/pets.openapi-source'
    await server.transformRequest(specUrl)
    const url = `${specUrl}?openapi-router=%5B%5D`
    assert.match((await server.transformRequest(url)).code, /pets/)
    if (external) {
      // External dependencies are discovered on first import, after root readiness.
      // Wait until the recursively watched child has actually been scanned.
      const deadline = Date.now() + 10000
      while (!server.watcher.getWatched()[join(directory, 'unwatched')]?.includes('calls')) {
        assert(Date.now() < deadline, 'External dependency watcher did not become ready')
        await delay(10)
      }
    }
    async function changeInput(input, mutate, expected) {
      const send = server.ws.send.bind(server.ws)
      let timeout
      const refreshed = new Promise((resolve, reject) => {
        timeout = setTimeout(
          () => reject(new Error(`No Vite reload after changing ${input}`)),
          10000,
        )
        server.ws.send = (...args) => {
          if (args[0]?.type === 'full-reload') resolve()
          return send(...args)
        }
      })
      try {
        mutate()
        await refreshed
        assert.match((await server.transformRequest(url)).code, expected)
      } finally {
        clearTimeout(timeout)
        server.ws.send = send
      }
    }
    const extra = join(directory, 'extra.txt')
    await changeInput(extra, () => writeFileSync(extra, 'new backend route'), /animals/)
    await changeInput(extra, () => rmSync(extra), /pets/)
    const env = join(directory, 'backend.env')
    await changeInput(env, () => writeFileSync(env, 'SETTING=value'), /configured/)
    await changeInput(env, () => rmSync(env), /pets/)
  })
}

test('Vite serves the previous document while a command source refreshes', async (t) => {
  const { directory, schema } = fixture(t)
  const exporter = join(directory, 'export.mjs')
  const gate = join(directory, 'unwatched/gate')
  const calls = () => readFileSync(join(directory, 'unwatched/calls'), 'utf8').length
  // An edit truncates the file first, so wait for an export to read it before the next one.
  const reads = () => readFileSync(join(directory, 'unwatched/reads'), 'utf8').length
  writeFileSync(
    exporter,
    readFileSync(exporter, 'utf8')
      .replace('readFileSync, appendFileSync', 'readFileSync, appendFileSync, existsSync')
      .replaceAll("readFileSync('schema.txt','utf8')", 'schema')
      .replace("'/pets':", "['/' + schema]:")
      .replace(
        'console.error(',
        `while (existsSync('unwatched/gate')) Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 20);
const schema = readFileSync('schema.txt', 'utf8');
appendFileSync('unwatched/reads', '1');
if (schema === 'broken') throw new Error('Broken backend');
console.error(`,
      ),
  )
  writeFileSync(join(directory, 'entry.ts'), "export { api } from './pets.openapi-source'")
  const errors = []
  const logger = createLogger('silent')
  logger.error = (message) => errors.push(message)
  const server = await createServer({
    configFile: false,
    root: directory,
    customLogger: logger,
    plugins: [openapi({ singleModuleInDev: true })],
    // Optimizing a newly found dependency also reloads the page, which this test counts.
    optimizeDeps: { noDiscovery: true },
    cacheDir: 'unwatched/.vite',
    server: { port: 0, watch: { useFsEvents: false, usePolling: false } },
  })
  t.after(() => server.close())
  let reloads = 0
  const send = server.ws.send.bind(server.ws)
  server.ws.send = (...args) => {
    if (args[0]?.type === 'full-reload') reloads++
    return send(...args)
  }
  async function until(condition, message) {
    const deadline = Date.now() + 10000
    while (!condition()) {
      assert(Date.now() < deadline, message)
      await delay(10)
    }
  }
  const watcherReady = new Promise((resolve) => server.watcher.once('ready', resolve))
  await server.listen()
  await watcherReady
  await server.transformRequest('/entry.ts')
  const code = async () => {
    server.moduleGraph.invalidateAll()
    return (await server.transformRequest('/pets.openapi-source')).code
  }
  assert.match(await code(), /"\/string"/)

  writeFileSync(gate, '')
  writeFileSync(schema, 'number')
  await until(() => calls() === 2, 'The changed input must start an export')
  assert.match(await code(), /"\/string"/, 'A running export must not block the page')
  // Another edit during the export must not make the page wait either.
  writeFileSync(schema, 'boolean')
  rmSync(gate)
  await until(() => reads() === 3, 'An edit during an export must start another one')
  await until(() => reloads === 1, 'A changed document must reload the page')
  assert.match(await code(), /"\/boolean"/)

  writeFileSync(schema, 'boolean')
  await until(() => reads() === 4, 'A saved input must be checked')
  writeFileSync(schema, 'broken')
  await until(() => errors.length > 0, 'A failed export must be reported')
  assert.match(errors[0], /Broken backend/)
  assert.match(await code(), /"\/boolean"/)
  assert.equal(reloads, 1, 'Neither an identical nor a failed export may reload the page')
})

test('Vite watches inputs added to a descriptor whose document stays the same', async (t) => {
  const { directory, file, content } = fixture(t)
  const exporter = join(directory, 'export.mjs')
  const added = join(directory, 'added/schema.txt')
  mkdirSync(join(directory, 'added'))
  writeFileSync(added, 'string')
  writeFileSync(
    exporter,
    readFileSync(exporter, 'utf8')
      .replaceAll("'schema.txt'", "'added/schema.txt'")
      .replace("'/pets':", "['/' + readFileSync('added/schema.txt','utf8')]:"),
  )
  const server = await createServer({
    configFile: false,
    root: directory,
    logLevel: 'silent',
    plugins: [openapi({ singleModuleInDev: true })],
    optimizeDeps: { noDiscovery: true },
    cacheDir: 'unwatched/.vite',
    server: { port: 0, watch: { useFsEvents: false, usePolling: false } },
  })
  t.after(() => server.close())
  const watcherReady = new Promise((resolve) => server.watcher.once('ready', resolve))
  await server.listen()
  await watcherReady
  const code = async () => (await server.transformRequest('/pets.openapi-source')).code
  assert.match(await code(), /"\/string"/)

  const calls = () => readFileSync(join(directory, 'unwatched/calls'), 'utf8').length
  const descriptor = JSON.parse(content)
  writeFileSync(
    file,
    JSON.stringify({ ...descriptor, inputs: [...descriptor.inputs, 'added/*.txt'] }),
  )
  const deadline = Date.now() + 10_000
  while (calls() < 2) {
    assert(Date.now() < deadline, 'The changed descriptor must start an export')
    await delay(10)
  }
  writeFileSync(added, 'number')
  while (!/"\/number"/.test(await code())) {
    assert(Date.now() < deadline, 'A change to the added input must refresh the document')
    await delay(20)
  }
})

test('Vite applies a sidecar added beside the exporter', async (t) => {
  const { directory } = fixture(t)
  writeFileSync(join(directory, 'entry.ts'), "export { api } from './pets.openapi-source'")
  const server = await createServer({
    configFile: false,
    root: directory,
    logLevel: 'silent',
    plugins: [openapi()],
    optimizeDeps: { noDiscovery: true },
    cacheDir: 'unwatched/.vite',
    server: { port: 0, watch: { useFsEvents: false, usePolling: false } },
  })
  t.after(() => server.close())
  const watcherReady = new Promise((resolve) => server.watcher.once('ready', resolve))
  await server.listen()
  await watcherReady
  await server.transformRequest('/entry.ts')
  await server.transformRequest('/pets.openapi-source')
  for (const [kind, parameter, reference, source] of [
    [
      'queries',
      'query',
      'pets.openapi-source.queries.ts',
      "const policy = {queryOptions: {staleTime: 42}}; export {policy as 'GET /pets'};",
    ],
    [
      'errors',
      'router',
      'createErrorHandler(',
      "const errors = {CONFLICT: {status: 409}}; export {errors as 'GET /pets'};",
    ],
  ]) {
    const url = `/pets.openapi-source?openapi-${parameter}=${encodeURIComponent(JSON.stringify(['pets', 'get']))}`
    const applied = async () => (await server.transformRequest(url)).code.includes(reference)
    assert.equal(await applied(), false)
    writeFileSync(join(directory, `pets.openapi-source.${kind}.ts`), source)
    const deadline = Date.now() + 10000
    while (!(await applied())) {
      assert(Date.now() < deadline, `The new ${kind} sidecar must be applied`)
      await delay(20)
    }
  }
})

test('the language server refreshes command-source hover types after backend changes', async (t) => {
  const { directory, schema } = fixture(t)
  const source =
    "import { api } from './pets.openapi-source';\nconst pet = await api.pets.get();\npet;"
  writeFileSync(join(directory, 'index.ts'), source)
  const rpc = rpcProcess(process.execPath, [compiler, '--lsp', '--stdio'], root)
  t.after(() => rpc.close())
  const uri = pathToFileURL(join(directory, 'index.ts')).href
  await rpc.request('initialize', {
    processId: process.pid,
    // TypeScript loads content mappers only from inside the editor's workspace folders.
    rootUri: pathToFileURL(root).href,
    initializationOptions: { runExternalCode: true },
    capabilities: {
      general: { positionEncodings: ['utf-16'] },
      textDocument: { hover: { contentFormat: ['plaintext'] } },
    },
  })
  rpc.notify('initialized', {})
  rpc.notify('textDocument/didOpen', {
    textDocument: { uri, languageId: 'typescript', version: 1, text: source },
  })
  const hover = () =>
    rpc.request('textDocument/hover', {
      textDocument: { uri },
      position: { line: 2, character: 1 },
    })
  assert.match(JSON.stringify(await hover()), /pet: string/)
  const methodHover = await rpc.request('textDocument/hover', {
    textDocument: { uri },
    position: { line: 1, character: source.split('\n')[1].indexOf('.get') + 2 },
  })
  assert.match(JSON.stringify(methodHover), /Open backend implementation/)
  assert.match(JSON.stringify(methodHover), /backend.py#L7/)
  writeFileSync(schema, 'number')
  rpc.notify('workspace/didChangeWatchedFiles', {
    changes: [{ uri: pathToFileURL(schema).href, type: 2 }],
  })
  assert.match(JSON.stringify(await hover()), /pet: number/)
  await rpc.request('shutdown')
  rpc.notify('exit')
})

test('the language server recovers when a missing shared descriptor appears', async (t) => {
  const { directory, file, content } = fixture(t)
  writeFileSync(file, JSON.stringify({ extends: './shared.json' }))
  const source =
    "import { api } from './pets.openapi-source';\nconst pet = await api.pets.get();\npet;"
  writeFileSync(join(directory, 'index.ts'), source)
  const rpc = rpcProcess(process.execPath, [compiler, '--lsp', '--stdio'], root)
  t.after(() => rpc.close())
  const uri = pathToFileURL(join(directory, 'index.ts')).href
  await rpc.request('initialize', {
    processId: process.pid,
    rootUri: pathToFileURL(root).href,
    initializationOptions: { runExternalCode: true },
    capabilities: {
      general: { positionEncodings: ['utf-16'] },
      textDocument: { hover: { contentFormat: ['plaintext'] } },
    },
  })
  rpc.notify('initialized', {})
  rpc.notify('textDocument/didOpen', {
    textDocument: { uri, languageId: 'typescript', version: 1, text: source },
  })
  const hover = () =>
    rpc.request('textDocument/hover', {
      textDocument: { uri },
      position: { line: 2, character: 1 },
    })
  assert.doesNotMatch(JSON.stringify(await hover()), /pet: string/)
  const shared = join(directory, 'shared.json')
  writeFileSync(shared, content)
  rpc.notify('workspace/didChangeWatchedFiles', {
    changes: [{ uri: pathToFileURL(shared).href, type: 1 }],
  })
  assert.match(JSON.stringify(await hover()), /pet: string/)
  await rpc.request('shutdown')
  rpc.notify('exit')
})

test('editors keep the previous document while a slow export runs, and command-line checks wait', async (t) => {
  const { directory, file, schema, content } = fixture(t)
  const descriptor = JSON.parse(content)
  const release = join(directory, 'release')
  writeFileSync(
    join(directory, 'slow.mjs'),
    `import { existsSync } from 'node:fs'
import { setTimeout } from 'node:timers/promises'
if (process.env.OPENAPI_ALLOW_OUTDATED !== '1')
  while (!existsSync(${JSON.stringify(release)})) await setTimeout(20)
await import('./export.mjs')
`,
  )
  writeFileSync(
    file,
    JSON.stringify({ ...descriptor, command: ['node', 'slow.mjs'], allowOutdated: true }),
  )
  const source =
    "import { api } from './pets.openapi-source';\nconst pet = await api.pets.get();\npet;"
  writeFileSync(join(directory, 'index.ts'), source)
  const rpc = rpcProcess(process.execPath, [compiler, '--lsp', '--stdio'], root)
  t.after(() => rpc.close())
  const uri = pathToFileURL(join(directory, 'index.ts')).href
  await rpc.request('initialize', {
    processId: process.pid,
    rootUri: pathToFileURL(root).href,
    initializationOptions: { runExternalCode: true },
    capabilities: {
      general: { positionEncodings: ['utf-16'] },
      textDocument: { hover: { contentFormat: ['plaintext'] } },
    },
  })
  rpc.notify('initialized', {})
  rpc.notify('textDocument/didOpen', {
    textDocument: { uri, languageId: 'typescript', version: 1, text: source },
  })
  const hover = async () =>
    JSON.stringify(
      await rpc.request('textDocument/hover', {
        textDocument: { uri },
        position: { line: 2, character: 1 },
      }),
    )
  const changed = (path) =>
    rpc.notify('workspace/didChangeWatchedFiles', {
      changes: [{ uri: pathToFileURL(path).href, type: 2 }],
    })
  assert.match(await hover(), /pet: string/)
  const { mtimeMs } = statSync(file)
  writeFileSync(schema, 'number')
  changed(schema)
  assert.match(await hover(), /pet: string/)

  writeFileSync(release, '')
  const deadline = Date.now() + 10_000
  while (statSync(file).mtimeMs === mtimeMs) {
    assert(Date.now() < deadline, 'The mapper did not announce the new document')
    await new Promise((resolve) => setTimeout(resolve, 20))
  }
  changed(file)
  assert.match(await hover(), /pet: number/)
  await rpc.request('shutdown')
  rpc.notify('exit')
})
