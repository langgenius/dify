import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { expect, it } from 'vite-plus/test'
import { parseCatalog } from '@/plugins/catalog'
import { typedInputSchema, validateInput } from './validate'

const doc = parseCatalog(readFileSync(join(__dirname, '../../test/fixtures/catalog.json')))
const run = doc.ops['run.console_app.workflow']!.input
const list = doc.ops['get.console_app']!.input

it('returns no details for valid input against the real schemas', () => {
  expect(
    validateInput(run, { app_id: 'a', inputs: {}, files: { doc: './r.pdf', pages: ['1.png'] } }),
  ).toEqual([])
  expect(validateInput(list, { workspace_id: 'not-a-uuid', limit: 5 })).toEqual([]) // formats are the server's job
})

it('reports missing required, wrong types and bad enums in the 422 detail shape', () => {
  expect(validateInput(run, { inputs: 'x' })).toContainEqual({
    type: 'required',
    loc: ['app_id'],
    msg: expect.stringContaining('required'),
  })
  expect(validateInput(run, { app_id: 'a', inputs: 'x' })).toContainEqual({
    type: 'type',
    loc: ['inputs'],
    msg: expect.stringContaining('object'),
  })
  expect(validateInput(list, { workspace_id: 'w', mode: 'agent' })).toContainEqual({
    type: 'enum',
    loc: ['mode'],
    msg: expect.stringContaining('allowed'),
  })
})

it('lets unknown keys through to the server', () => {
  expect(validateInput(run, { app_id: 'a', inputs: {}, extra: 1 })).toEqual([])
})

it('reports original property names from JSON Pointer paths', () => {
  const schema = {
    type: 'object',
    properties: {
      'a/b': {
        type: 'object',
        properties: { '~1': { type: 'number' }, '': { type: 'number' } },
      },
    },
  }
  const details = validateInput(schema, { 'a/b': { '~1': 'wrong', '': 'wrong' } })
  expect(details.map((detail) => detail.loc)).toEqual([
    ['a/b', '~1'],
    ['a/b', ''],
  ])
})

it('takes one path for a file field, and still refuses what is neither a path nor files', () => {
  const schema = typedInputSchema(doc.ops['check.console_app.package']!)

  expect(validateInput(schema, { app_id: 'a', files: './app' })).toEqual([])
  expect(validateInput(schema, { app_id: 'a', files: { 'app.yaml': './app/app.yaml' } })).toEqual(
    [],
  )
  expect(validateInput(schema, { app_id: 'a', files: 42 })).not.toEqual([])
  expect(validateInput(schema, { app_id: './app', files: undefined })).not.toEqual([])
})

it('takes no lone path where each file belongs to a variable', () => {
  const schema = typedInputSchema(doc.ops['run.console_app.workflow']!)
  const run = { app_id: 'a', inputs: {} }

  expect(validateInput(schema, { ...run, files: './report.pdf' })).not.toEqual([])
  expect(validateInput(schema, { ...run, files: { report: './report.pdf' } })).toEqual([])
  expect(validateInput(schema, { ...run, attachments: './report.pdf' })).toEqual([])
})
