import type { SwaggerDocument } from './api-documents.ts'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'
import { describe, expect, it } from 'vite-plus/test'
import { loadSurface, parseContractSpecifier, schemaVariables } from './load.ts'
import { renderApi, renderConsole } from './render.ts'
import communitySource from './surfaces/community.source.json' with { type: 'json' }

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
    expect(typescript).toContain(
      `/** [Open backend implementation](${href}#L17) */\nexport type Pet =`,
    )
    expect(typescript).toContain(
      `/** [Open backend implementation](${href}#L42) */\nexport type PostPetsData =`,
    )
  })

  it('splits Console modules by segment and declares shared names once for TypeScript', async () => {
    const { modules, typescript } = await renderConsole(document, { openapi: '3.1.0', paths: {} })
    expect(Object.keys(modules)).toEqual(
      expect.arrayContaining(['pets/zod.gen', 'toys/orpc.gen', 'orpc.gen', 'router.gen']),
    )
    expect(modules['toys/orpc.gen']).not.toContain('/pets')
    expect(typescript.match(/^export type Pet =/gm)).toHaveLength(1)
    expect(typescript).toContain('export const { pets } =')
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

it('invalidates types and modules for the same backend settings', () => {
  expect(communitySource.env).toEqual(expect.arrayContaining(schemaVariables))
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
