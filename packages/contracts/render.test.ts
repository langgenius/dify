import type { SwaggerDocument } from './api-documents.ts'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { describe, expect, it, vi } from 'vite-plus/test'
import { renderDeclarations } from './declarations.ts'
import { inputsRevision, loadSurface, parseContractSpecifier, reuseDocuments } from './load.ts'
import { renderApi, renderConsole, renderDocument } from './render.ts'

const response = (name: string) => ({
  content: { 'application/json': { schema: { $ref: `#/components/schemas/${name}` } } },
})
const file = resolve(import.meta.dirname, 'backend (models)*/models.py')

const document: SwaggerDocument = {
  openapi: '3.1.0',
  info: { title: 'Pets', version: '1' },
  paths: {
    '/pets': {
      post: {
        'x-source-location': { file, line: 42 },
        requestBody: response('Pet'),
        responses: { 200: response('Pet'), 409: response('PetConflictError') },
      },
    },
    '/pets/events': {
      get: {
        'x-dify-typed-event-stream-response': 'Pet',
        responses: {
          200: {
            content: { 'text/event-stream': { schema: { $ref: '#/components/schemas/Pet' } } },
          },
        },
      },
    },
    '/toys': { get: { responses: { 200: response('Pet') } } },
  },
  components: {
    schemas: {
      Pet: {
        type: 'object',
        required: ['name'],
        properties: { name: { type: 'string' } },
        'x-source-location': { file, line: 17 },
      },
      ErrorBody: { type: 'object', properties: { code: { type: 'string' } } },
      PetConflictError: {
        allOf: [
          { $ref: '#/components/schemas/ErrorBody' },
          {
            type: 'object',
            properties: { code: { const: 'pet_conflict' }, status: { const: 409 } },
          },
        ],
      },
    },
  },
}

describe('rendered contracts', () => {
  it('declares documented errors and typed event streams', async () => {
    const { modules } = await renderApi(document)
    expect(modules['orpc.gen']).toContain(
      '.errors({ "pet_conflict": { status: 409, data: zPetConflictError } })',
    )
    expect(modules['orpc.gen']).toContain('.output(eventIterator(zGetPetsEventsResponse))')
    expect(modules['errors.gen']).toContain('export { postPetsErrors as "POST /pets" }')
    // Only what the error needs, and removable when its map is unused.
    expect(modules['errors.gen']).toContain('const zPetConflictError = /* @__PURE__ */')
    expect(modules['errors.gen']).not.toMatch(/zod\.gen|zPet\b/)
  })

  it('links types and operation envelopes to their backend source', async () => {
    const { typescript } = await renderApi(document)
    const href = pathToFileURL(file)
      .href.replaceAll('*', '%2A')
      .replaceAll('(', '%28')
      .replaceAll(')', '%29')
    expect(typescript).toContain(`/** [Open backend implementation](${href}#L17) */\ntype Pet =`)
    expect(typescript).toContain(
      `/** [Open backend implementation](${href}#L42) */\ntype PostPetsData =`,
    )
  })

  it('splits Console modules by segment and declares shared names once for TypeScript', async () => {
    const { modules, typescript } = await renderConsole(document, { openapi: '3.1.0', paths: {} })
    expect(Object.keys(modules)).toEqual(
      expect.arrayContaining(['pets/zod.gen', 'toys/orpc.gen', 'orpc.gen', 'router.gen']),
    )
    expect(modules['toys/orpc.gen']).not.toContain('/pets')
    expect(typescript.match(/^type Pet =/gm)).toHaveLength(1)
    expect(typescript).toContain('const { pets } =')
    // Editors offer identifiers for import, so no export of the shared file may be one.
    expect(typescript).toContain("type Pet as '#Pet'")
    expect(typescript).not.toMatch(/^export (?!\{)/m)
  })
})

describe('contract modules', () => {
  it('resolves only rendered API specifiers', () => {
    expect(parseContractSpecifier('@dify/contracts/api/console/apps/zod.gen')).toEqual({
      module: 'apps/zod.gen',
      surface: 'console',
    })
    expect(parseContractSpecifier('@dify/contracts/enterprise-app-deploy/types.gen')).toEqual({
      module: 'types.gen',
      surface: 'enterprise-app-deploy',
    })
    expect(parseContractSpecifier('@dify/contracts/marketplace')).toBeUndefined()
    expect(parseContractSpecifier('@dify/contracts/api/console/../../load')).toBeUndefined()
  })

  it('renders the retained Enterprise snapshots', () => {
    expect(loadSurface('enterprise').modules['orpc.gen']).toContain('export const contract')
    expect(loadSurface('enterprise-app-deploy').modules['types.gen']).toContain('RuntimeState')
  })
})

it('names error maps by route when a deprecated spelling shares the operation', async () => {
  const pets = { post: document.paths!['/pets']!.post }
  const { modules } = await renderApi({
    ...document,
    paths: { '/my-pets': pets, '/my_pets': pets },
  })
  const errors = modules['errors.gen']!
  expect(errors).toContain('as "POST /my-pets" }')
  expect(errors).toContain('as "POST /my_pets" }')
  const names = [...errors.matchAll(/^const (\w+Errors\d*) =/gm)].map(([, name]) => name)
  expect(new Set(names).size).toBe(2)
})

it('keeps the errors of a deprecated spelling separate', async () => {
  const pets = document.paths!['/pets']!.post as object
  const { modules } = await renderApi({
    ...document,
    paths: {
      '/my-pets': { post: pets },
      '/my_pets': { post: { ...pets, responses: { 200: response('Pet') } } },
    },
  })
  expect(modules['errors.gen']).toContain('as "POST /my-pets" }')
  expect(modules['errors.gen']).not.toContain('as "POST /my_pets" }')
  expect(modules['orpc.gen']!.match(/\.errors\(/g)).toHaveLength(1)
})

it('declares each module with only its own names', async () => {
  const rendered = await renderConsole(document, { openapi: '3.1.0', paths: {} })
  const declarations = renderDeclarations('console', rendered)
  const declared = (module: string) =>
    declarations
      .split(`declare module '@dify/contracts/api/console/${module}' {`)[1]
      ?.split('\n}')[0]
  expect(Object.keys(rendered.exports).sort()).toEqual(Object.keys(rendered.modules).sort())
  expect(declared('pets/zod.gen')).toContain('zPostPetsBody')
  expect(declared('toys/zod.gen')).not.toContain('zPostPetsBody')
  expect(declared('pets/types.gen')).not.toContain('zPostPetsBody')
  expect(declared('pets/orpc.gen')).toContain("Pick<(typeof surface)['#contract'], 'pets'>")
  expect(declared('pets/errors.gen')).toContain('errors as "POST /pets"')
  expect(declared('cats/zod.gen')).toBeUndefined()
  // The runtime module offers the same names, without the generator's internal steps.
  expect(
    [...rendered.modules['pets/orpc.gen']!.matchAll(/^export const (\w+)/gm)].map(
      ([, name]) => name,
    ),
  ).toEqual(['pets', 'contract'])
})

it('renders only the segments whose document changed', async () => {
  const fast = { openapi: '3.1.0', paths: {} }
  const renderDocuments = vi.fn(renderDocument)
  const first = reuseDocuments({}, 'generator', renderDocuments)
  await renderConsole(document, fast, first.render)
  const segments = renderDocuments.mock.calls.length
  expect(segments).toBeGreaterThan(1)

  const changed = structuredClone(document)
  changed.paths!['/toys/new'] = {
    get: { operationId: 'getToysNew', responses: { 200: response('Pet') } },
  }
  // The cache is a JSON file.
  const cached = JSON.parse(JSON.stringify(first.current))
  const second = reuseDocuments(cached, 'generator', renderDocuments)
  const rendered = await renderConsole(changed, fast, second.render)
  expect(renderDocuments).toHaveBeenCalledTimes(segments + 1)
  expect(rendered).toEqual(await renderConsole(changed, fast))

  const upgraded = reuseDocuments(cached, 'new generator', renderDocuments)
  await renderConsole(document, fast, upgraded.render)
  expect(renderDocuments).toHaveBeenCalledTimes(segments * 2 + 1)
})

it('ignores the content of files the export did not read, but not their presence', () => {
  const unread = new Set(['api/tasks/mail.py'])
  const inputs = { 'api/controllers/pets.py': 'one', 'api/tasks/mail.py': 'one' }
  const revision = (files: Record<string, string>) =>
    inputsRevision(new Map(Object.entries(files)), unread)
  const original = revision(inputs)
  expect(revision({ ...inputs, 'api/tasks/mail.py': 'two' })).toBe(original)
  expect(revision({ ...inputs, 'api/controllers/pets.py': 'two' })).not.toBe(original)
  expect(revision({ ...inputs, 'api/tasks/new.py': 'one' })).not.toBe(original)
  expect(revision({ 'api/controllers/pets.py': 'one' })).not.toBe(original)
})
