import { appendFileSync, readFileSync, writeFileSync } from 'node:fs'

/**
 * Reports how the API contracts differ between two exports of the backend's OpenAPI documents.
 * It runs in CI before dependencies are installed, so it only uses Node.js.
 */

type Json = Record<string, unknown>
type Direction = 'request' | 'response'
type Change = { text: string; breaking: Direction[] }
type Variant = { key: string; schema: Json }
type Operation = { request: Json; response: Json }
type Entry = { subject: string; text: string; breaking: boolean }
export type DocumentReport = { name: string; entries: Entry[] }

export const commentMarker = '<!-- dify-api-contract-changes -->'
/** GitHub rejects comments above 65,536 characters. */
const commentLimit = 60_000
const methods = new Set(['get', 'put', 'post', 'delete', 'options', 'head', 'patch', 'trace'])
const schemaPrefix = '#/components/schemas/'
/** Keywords that describe a schema's structure, which `compareSchemas` reads separately. */
const structure = new Set([
  '$ref',
  'additionalProperties',
  'allOf',
  'anyOf',
  'const',
  'enum',
  'items',
  'nullable',
  'oneOf',
  'properties',
  'required',
  'type',
])
/** Keywords that change neither the types nor the validation of a contract. */
const documentation = new Set([
  'deprecated',
  'description',
  'discriminator',
  'example',
  'examples',
  'externalDocs',
  'title',
])

const record = (value: unknown): value is Json =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
const object = (value: unknown): Json => (record(value) ? value : {})
const list = (value: unknown): unknown[] => (Array.isArray(value) ? value : [])
const names = (value: unknown) =>
  new Set(list(value).filter((item): item is string => typeof item === 'string'))
const union = (...values: Json[]) => [...new Set(values.flatMap(Object.keys))].sort()

function stable(value: unknown): string {
  return JSON.stringify(value, (_key, item: unknown) =>
    record(item)
      ? Object.fromEntries(
          Object.keys(item)
            .sort()
            .map((key) => [key, item[key]]),
        )
      : item,
  )
}

function resolvePointer(document: Json, value: unknown): Json {
  let current = object(value)
  for (let depth = 0; typeof current.$ref === 'string' && depth < 10; depth += 1) {
    let target: unknown = document
    for (const part of current.$ref.slice(2).split('/'))
      target = object(target)[part.replaceAll('~1', '/').replaceAll('~0', '~')]
    current = object(target)
  }
  return current
}

const referenceName = (schema: Json) =>
  typeof schema.$ref === 'string' && schema.$ref.startsWith(schemaPrefix)
    ? schema.$ref.slice(schemaPrefix.length)
    : undefined

const isCompared = (keyword: string) =>
  !structure.has(keyword) && !documentation.has(keyword) && !keyword.startsWith('x-')

/** Splits a schema into the alternatives it accepts, so unions compare without regard to order. */
function variants(value: unknown): Variant[] {
  const schema = object(value)
  // Keywords beside the alternatives, such as `default`, apply to each of them.
  const shared = Object.fromEntries(
    Object.entries(schema).filter(([keyword]) => isCompared(keyword)),
  )
  return alternatives(schema).map((variant) =>
    // `nullable` has no place for keywords, so a null alternative never carries any.
    variant.key === 'null' ? variant : { ...variant, schema: { ...shared, ...variant.schema } },
  )
}

function alternatives(schema: Json): Variant[] {
  const nullable: Variant[] = schema.nullable === true ? [{ key: 'null', schema: {} }] : []
  const reference = referenceName(schema)
  if (reference) return [{ key: reference, schema }, ...nullable]
  for (const keyword of ['anyOf', 'oneOf']) {
    if (Array.isArray(schema[keyword])) return [...schema[keyword].flatMap(variants), ...nullable]
  }
  if (Array.isArray(schema.allOf)) {
    const parts = schema.allOf.map(variants)
    if (parts.length === 1) return [...parts[0]!, ...nullable]
    const key = parts.map((part) => part.map((item) => item.key).join(' | ')).join(' & ')
    return [{ key, schema }, ...nullable]
  }
  if ('const' in schema) return [{ key: JSON.stringify(schema.const), schema: {} }, ...nullable]
  if (Array.isArray(schema.enum))
    return [...schema.enum.map((item) => ({ key: JSON.stringify(item), schema: {} })), ...nullable]
  const types = Array.isArray(schema.type)
    ? schema.type.map(String)
    : [typeof schema.type === 'string' ? schema.type : record(schema.properties) ? 'object' : 'any']
  return [...types.map((key) => ({ key, schema: key === 'null' ? {} : schema })), ...nullable]
}

function describe(value: unknown): string {
  const text = variants(value).map(({ key, schema }) =>
    key === 'array' && record(schema.items) ? `Array<${describe(schema.items)}>` : key,
  )
  return [...new Set(text)].join(' | ')
}

const both: Direction[] = ['request', 'response']

/** Tells whether a changed keyword may reject values that were valid before. */
function tightens(keyword: string, before: unknown, after: unknown): boolean {
  if (after === undefined || keyword === 'default') return false
  if (typeof before === 'number' && typeof after === 'number') {
    if (/max/i.test(keyword)) return after < before
    if (/min/i.test(keyword)) return after > before
  }
  return true
}

function compareKeywords(before: Json, after: Json, path: string, changes: Change[]) {
  for (const keyword of union(before, after)) {
    if (!isCompared(keyword)) continue
    const from = before[keyword]
    const to = after[keyword]
    if (stable(from) === stable(to)) continue
    const show = (value: unknown) => (value === undefined ? 'none' : stable(value))
    const text = `${path}: ${keyword} ${show(from)} → ${show(to)}`
    // Every alternative repeats the keywords that they share.
    if (changes.some((change) => change.text === text)) continue
    const breaking: Direction[] = []
    if (tightens(keyword, from, to)) breaking.push('request')
    // Existing clients validate responses against the previous limits.
    if (tightens(keyword, to, from)) breaking.push('response')
    changes.push({ text, breaking })
  }
}

type Documents = { before: Json; after: Json }

export function compareSchemas(
  before: unknown,
  after: unknown,
  path: string,
  documents: Documents,
  changes: Change[] = [],
  visited = new Set<string>(),
): Change[] {
  if (stable(before) === stable(after)) return changes
  const previous = variants(before)
  const next = variants(after)
  const removed = previous.filter(({ key }) => !next.some((item) => item.key === key))
  const added = next.filter(({ key }) => !previous.some((item) => item.key === key))

  const [from] = removed
  const [to] = added
  if (
    from &&
    to &&
    removed.length === 1 &&
    added.length === 1 &&
    referenceName(from.schema) &&
    referenceName(to.schema)
  ) {
    // A renamed or replaced schema only matters as far as its content differs.
    const pair = `${from.key}\0${to.key}`
    if (!visited.has(pair)) {
      changes.push({ text: `${path}: type name ${from.key} → ${to.key}`, breaking: [] })
      compareKeywords(from.schema, to.schema, path, changes)
      compareSchemas(
        resolvePointer(documents.before, from.schema),
        resolvePointer(documents.after, to.schema),
        path,
        documents,
        changes,
        new Set([...visited, pair]),
      )
    }
  } else if (removed.length || added.length) {
    const breaking: Direction[] = []
    if (removed.length && !next.some(({ key }) => key === 'any')) breaking.push('request')
    if (added.length && !previous.some(({ key }) => key === 'any')) breaking.push('response')
    changes.push({ text: `${path}: ${describe(before)} → ${describe(after)}`, breaking })
  }

  const compared = new Set<string>()
  for (const { key, schema } of previous) {
    if (compared.has(key)) continue
    compared.add(key)
    const left = previous.filter((item) => item.key === key)
    const right = next.filter((item) => item.key === key)
    if (!right.length || stable(left) === stable(right)) continue
    if (left.length > 1 || right.length > 1 || key.includes(' & ')) {
      changes.push({ text: `${path}: one of its ${key} alternatives changed`, breaking: both })
      continue
    }
    const target = right[0]!.schema
    compareKeywords(schema, target, path, changes)
    // Same-named schemas are compared once, as components.
    if (referenceName(schema)) continue
    if (record(schema.items) || record(target.items))
      compareSchemas(schema.items, target.items, `${path}[]`, documents, changes, visited)
    compareProperties(schema, target, path, documents, changes, visited)
  }
  return changes
}

function compareProperties(
  before: Json,
  after: Json,
  path: string,
  documents: Documents,
  changes: Change[],
  visited: Set<string>,
) {
  const previous = object(before.properties)
  const next = object(after.properties)
  const wasRequired = names(before.required)
  const isRequired = names(after.required)
  for (const name of union(previous, next)) {
    const property = `${path}.${name}`
    if (!(name in previous)) {
      const required = isRequired.has(name)
      changes.push({
        text: `${property}: added, ${required ? 'required' : 'optional'} ${describe(next[name])}`,
        breaking: required ? ['request'] : [],
      })
    } else if (!(name in next)) {
      changes.push({ text: `${property}: removed`, breaking: both })
    } else {
      if (wasRequired.has(name) !== isRequired.has(name))
        changes.push({
          text: `${property}: now ${isRequired.has(name) ? 'required' : 'optional'}`,
          breaking: [isRequired.has(name) ? 'request' : 'response'],
        })
      compareSchemas(previous[name], next[name], property, documents, changes, visited)
    }
  }
  if (record(before.additionalProperties) && record(after.additionalProperties)) {
    compareSchemas(
      before.additionalProperties,
      after.additionalProperties,
      `${path}.*`,
      documents,
      changes,
      visited,
    )
  } else if (
    stable(before.additionalProperties ?? true) !== stable(after.additionalProperties ?? true)
  ) {
    changes.push({
      text: `${path}: additional properties changed`,
      breaking: after.additionalProperties === false ? ['request'] : both,
    })
  }
}

/** Views an operation's inputs and outputs as two objects, so one comparison covers all of it. */
function readOperations(document: Json): Map<string, Operation> {
  const operations = new Map<string, Operation>()
  for (const [path, pathItem] of Object.entries(object(document.paths))) {
    const item = object(pathItem)
    for (const [method, value] of Object.entries(item)) {
      if (!methods.has(method)) continue
      const operation = object(value)
      const inputs: Json = {}
      const required: string[] = []
      for (const entry of [...list(item.parameters), ...list(operation.parameters)]) {
        const parameter = resolvePointer(document, entry)
        const name = `${String(parameter.in)}.${String(parameter.name)}`
        inputs[name] = parameter.schema ?? {}
        if (parameter.required === true) required.push(name)
      }
      const body = resolvePointer(document, operation.requestBody)
      for (const [type, media] of Object.entries(object(body.content))) {
        const name = `body (${type})`
        inputs[name] = object(media).schema ?? {}
        if (body.required === true) required.push(name)
      }
      const outputs: Json = {}
      for (const [status, entry] of Object.entries(object(operation.responses))) {
        const content = Object.entries(object(resolvePointer(document, entry).content))
        if (!content.length) outputs[status] = { const: 'no content' }
        for (const [type, media] of content)
          outputs[`${status} (${type})`] = object(media).schema ?? {}
      }
      operations.set(`${method.toUpperCase()} ${path}`, {
        request: { type: 'object', properties: inputs, required },
        response: { type: 'object', properties: outputs, required: Object.keys(outputs) },
      })
    }
  }
  return operations
}

/** Finds the operations that send or return each named schema, directly or through others. */
function readUsage(document: Json, operations: Map<string, Operation>) {
  const schemas = object(object(document.components).schemas)
  const direct = (value: unknown, found = new Set<string>()): Set<string> => {
    if (Array.isArray(value)) for (const item of value) direct(item, found)
    else if (record(value)) {
      const name = referenceName(value)
      if (name) found.add(name)
      for (const item of Object.values(value)) direct(item, found)
    }
    return found
  }
  const references = new Map(Object.entries(schemas).map(([name, value]) => [name, direct(value)]))
  const usage = new Map<string, Record<Direction, Set<string>>>()
  for (const [operation, sides] of operations) {
    for (const direction of both) {
      const pending = [...direct(sides[direction])]
      const seen = new Set(pending)
      for (let name = pending.pop(); name !== undefined; name = pending.pop()) {
        const entry = usage.get(name) ?? { request: new Set(), response: new Set() }
        entry[direction].add(operation)
        usage.set(name, entry)
        for (const next of references.get(name) ?? []) {
          if (seen.has(next)) continue
          seen.add(next)
          pending.push(next)
        }
      }
    }
  }
  return usage
}

function compareDocument(name: string, before: Json, after: Json): DocumentReport {
  const documents = { before, after }
  const entries: Entry[] = []
  const previous = readOperations(before)
  const next = readOperations(after)
  for (const key of [...new Set([...previous.keys(), ...next.keys()])].sort()) {
    const from = previous.get(key)
    const to = next.get(key)
    if (!from || !to) {
      entries.push({ subject: key, text: from ? 'removed' : 'added', breaking: !to })
      continue
    }
    for (const direction of both) {
      for (const change of compareSchemas(from[direction], to[direction], direction, documents))
        entries.push({
          subject: key,
          text: change.text,
          breaking: change.breaking.includes(direction),
        })
    }
  }

  const beforeSchemas = object(object(before.components).schemas)
  const afterSchemas = object(object(after.components).schemas)
  const beforeUsage = readUsage(before, previous)
  const afterUsage = readUsage(after, next)
  for (const schema of Object.keys(beforeSchemas).sort()) {
    // An added or removed schema shows up where operations or other schemas start or stop using it.
    if (!(schema in afterSchemas)) continue
    const used = (direction: Direction) =>
      [...(afterUsage.get(schema)?.[direction] ?? [])].filter((operation) =>
        beforeUsage.get(schema)?.[direction].has(operation),
      )
    const users = { request: used('request'), response: used('response') }
    const operations = [...new Set([...users.request, ...users.response])].sort()
    if (!operations.length) continue
    const suffix = operations.length > 1 ? ` and ${operations.length - 1} more` : ''
    const changes = compareSchemas(beforeSchemas[schema], afterSchemas[schema], schema, documents)
    for (const change of changes)
      entries.push({
        subject: `${operations[0]}${suffix}`,
        text: change.text,
        breaking: change.breaking.some((direction) => users[direction].length > 0),
      })
  }
  return { name, entries }
}

export function compareDocuments(before: Json, after: Json): DocumentReport[] {
  return union(before, after)
    .map((name) =>
      compareDocument(
        name.replace(/-openapi\.json$/, ''),
        object(before[name]),
        object(after[name]),
      ),
    )
    .filter(({ entries }) => entries.length > 0)
}

/** Shows text from the schemas as code, so it can neither format the comment nor mention anyone. */
const code = (text: string) => `\`${text.replaceAll('`', "'").replaceAll(/\s+/g, ' ')}\``

export function formatReport(reports: DocumentReport[], limit = Infinity): string {
  const entries = reports.flatMap((report) => report.entries)
  const breaking = entries.filter((entry) => entry.breaking).length
  const header = [
    commentMarker,
    '### API contract changes',
    '',
    entries.length
      ? `**${breaking}** potentially breaking, **${entries.length - breaking}** other. Descriptions and examples are not compared.`
      : 'No API contract changes.',
    '',
  ].join('\n')

  // Breaking changes come first in every document, and are the last to be cut.
  const sections = [true, false].flatMap((isBreaking) =>
    reports.map((report) => ({
      title: `${report.name}: ${isBreaking ? 'potentially breaking' : 'other changes'}`,
      open: isBreaking,
      lines: report.entries
        .filter((entry) => entry.breaking === isBreaking)
        .map((entry) => `- ${code(entry.subject)} — ${code(entry.text)}\n`),
    })),
  )
  let body = header
  let omitted = 0
  for (const { title, open, lines } of sections) {
    if (!lines.length) continue
    const start = `\n<details${open ? ' open' : ''}>\n<summary>${title} (${lines.length})</summary>\n\n`
    const end = '\n</details>\n'
    let section = ''
    for (const line of lines) {
      if (body.length + start.length + section.length + line.length + end.length > limit)
        omitted += 1
      else section += line
    }
    if (section) body += `${start}${section}${end}`
  }
  if (omitted) body += `\n${omitted} more changes are listed in the job summary.\n`
  return body
}

if (import.meta.main) {
  const [before, after, output] = process.argv.slice(2)
  if (!before || !after || !output)
    throw new Error('Usage: compare-openapi-documents.ts <before.json> <after.json> <comment.md>')
  const read = (file: string) => object(JSON.parse(readFileSync(file, 'utf8')))
  const reports = compareDocuments(read(before), read(after))
  writeFileSync(output, formatReport(reports, commentLimit))
  // A job summary may hold 1 MiB.
  if (process.env.GITHUB_STEP_SUMMARY)
    appendFileSync(process.env.GITHUB_STEP_SUMMARY, formatReport(reports, 900_000))
  if (process.env.GITHUB_OUTPUT)
    appendFileSync(process.env.GITHUB_OUTPUT, `changed=${reports.length > 0}\n`)
}
