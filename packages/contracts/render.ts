import type { SwaggerDocument } from './api-documents.ts'
import type { OrpcErrorEntry } from './api-generation.ts'
import type { GenerationConfig } from './typescript-generation.ts'
import { isAbsolute } from 'node:path'
import { pathToFileURL } from 'node:url'
import { createClient } from '@hey-api/openapi-ts'
import ts from 'typescript'
import {
  cloneDocumentWithPaths,
  groupConsolePaths,
  mergeFastOpenApiConsoleSwagger,
  normalizeApiSwagger,
  segmentWords,
  toCamelCase,
  toKebabCase,
} from './api-documents.ts'
import { createApiConfig, orpcErrorMaps } from './api-generation.ts'
import { createEnterpriseConfig } from './enterprise-generation.ts'
import { getTypedEventStreamOperations } from './event-streams.ts'

export type Surface =
  | 'console'
  | 'web'
  | 'service'
  | 'openapi'
  | 'enterprise'
  | 'enterprise-app-deploy'

export type RenderedSurface = {
  /** Runtime modules by the path after the surface, such as `apps/zod.gen` or `orpc.gen`. */
  modules: Record<string, string>
  /** One module with every public name of the surface, read by TypeScript only. */
  typescript: string
}

type Generated = { types: string; zod: string; orpc: string; errors: string }

/** Links generated types to the Python code that declares them. */
function sourceLinks(
  context: NonNullable<Awaited<ReturnType<typeof createClient>>[number]>,
  document: SwaggerDocument,
) {
  const links = new Map<string, string>()
  for (const symbol of context.gen.symbols.registered()) {
    const path: unknown = symbol.meta?.path
    if (!Array.isArray(path)) continue
    let node: unknown = document
    for (const part of path)
      node =
        node && typeof node === 'object'
          ? (node as Record<string, unknown>)[String(part)]
          : undefined
    const source = (node as Record<string, unknown> | undefined)?.['x-source-location'] as
      | { file?: unknown; line?: unknown }
      | undefined
    if (typeof source?.file !== 'string' || !isAbsolute(source.file)) continue
    if (!Number.isSafeInteger(source.line) || (source.line as number) < 1) continue
    const url = pathToFileURL(source.file)
    url.hash = `L${String(source.line)}`
    const href = url.href.replaceAll('*', '%2A').replaceAll('(', '%28').replaceAll(')', '%29')
    links.set(symbol.finalName, `/** [Open backend implementation](${href}) */\n`)
  }
  return links
}

const parse = (source: string) =>
  ts.createSourceFile('contract.ts', source, ts.ScriptTarget.Latest, true)

const declaredName = (statement: ts.Statement): string | undefined => {
  if (ts.isVariableStatement(statement))
    return statement.declarationList.declarations[0]?.name.getText()
  if (ts.isTypeAliasDeclaration(statement) || ts.isInterfaceDeclaration(statement))
    return `type ${statement.name.text}`
  return undefined
}

const routeOperationId = (expression: ts.Expression): string | undefined => {
  let current: ts.Node = expression
  while (ts.isCallExpression(current) && ts.isPropertyAccessExpression(current.expression)) {
    const options = current.arguments[0]
    if (
      current.expression.name.text === 'route' &&
      options &&
      ts.isObjectLiteralExpression(options)
    )
      for (const property of options.properties)
        if (
          ts.isPropertyAssignment(property) &&
          property.name.getText() === 'operationId' &&
          ts.isStringLiteral(property.initializer)
        )
          return property.initializer.text
    current = current.expression.expression
  }
  return undefined
}

/**
 * The generator re-cases schema names (`A709B7A1` can become `A709b7a1`), so look the zod export
 * up case-insensitively. A missing or ambiguous name fails instead of dropping the error body.
 */
function zodNames(zod: string) {
  const byLowerName = new Map<string, string[]>()
  for (const [, name] of zod.matchAll(/^export const (\w+)/gm)) {
    const key = name!.toLowerCase()
    byLowerName.set(key, [...(byLowerName.get(key) ?? []), name!])
  }
  return (schemaName: string) => {
    const wanted = `z${schemaName}`
    const candidates = byLowerName.get(wanted.toLowerCase()) ?? []
    const name = candidates.find((candidate) => candidate === wanted) ?? candidates[0]
    if (!name || (name !== wanted && candidates.length > 1))
      throw new Error(`No single zod schema for error component ${schemaName}: ${candidates}`)
    return name
  }
}

/**
 * Copies only the schemas that error maps need. Importing them from `zod.gen` would add them to the
 * chunks of every page that uses another schema of that module.
 */
function errorSchemas(zod: string, names: Iterable<string>) {
  const declarations = new Map<string, ts.VariableDeclaration>()
  for (const statement of parse(zod).statements)
    if (ts.isVariableStatement(statement))
      for (const declaration of statement.declarationList.declarations)
        declarations.set(declaration.name.getText(), declaration)
  const needed = new Set<string>()
  const select = (name: string) => {
    if (needed.has(name)) return
    needed.add(name)
    const visit = (node: ts.Node) => {
      if (ts.isIdentifier(node) && declarations.has(node.text)) select(node.text)
      ts.forEachChild(node, visit)
    }
    visit(declarations.get(name)!.initializer!)
  }
  for (const name of names) select(name)
  return [...declarations]
    .filter(([name]) => needed.has(name))
    .map(
      ([name, { initializer, type }]) =>
        `const ${name}${type ? `: ${type.getText()}` : ''} = /* @__PURE__ */ (() => ${initializer!.getText()})();\n`,
    )
    .join('')
}

/** Adds what `@hey-api/openapi-ts` cannot express: typed SSE outputs and documented errors. */
function completeContract(
  source: { orpc: string; zod: string },
  document: SwaggerDocument,
  streams: { operationId: string }[],
): Pick<Generated, 'orpc' | 'errors'> {
  const errorMaps = orpcErrorMaps(document)
  const zodName = zodNames(source.zod)
  const routes = new Map<string, string>()
  for (const [route, item] of Object.entries(document.paths ?? {}))
    for (const [method, operation] of Object.entries(item)) {
      const id = (operation as { operationId?: unknown } | null)?.operationId
      if (typeof id === 'string') routes.set(id, `${method.toUpperCase()} ${route}`)
    }
  const streamIds = new Set(streams.map(({ operationId }) => operationId))
  const patchedStreams = new Set<string>()
  const imports = new Set<string>()
  const edits: { at: number; end: number; text: string }[] = []
  const errors: string[] = []
  const renderErrors = (entries: OrpcErrorEntry[]) =>
    `{ ${entries
      .map(({ code, schemaName, status }) => {
        const name = zodName(schemaName)
        imports.add(name)
        return `${JSON.stringify(code)}: { status: ${status}, data: ${name} }`
      })
      .join(', ')} }`
  for (const statement of parse(source.orpc).statements) {
    if (!ts.isVariableStatement(statement)) continue
    for (const { initializer } of statement.declarationList.declarations) {
      const id = initializer && routeOperationId(initializer)
      if (!id) continue
      if (streamIds.has(id)) {
        const schema = `z${id.charAt(0).toUpperCase()}${id.slice(1)}Response`
        const at = source.orpc.indexOf(`.output(${schema})`, initializer.pos)
        if (at < 0 || at > initializer.end) throw new Error(`No event stream output for ${id}`)
        patchedStreams.add(id)
        edits.push({
          at,
          end: at + `.output(${schema})`.length,
          text: `.output(eventIterator(${schema}))`,
        })
      }
      const entries = errorMaps.get(id)
      if (!entries) continue
      const map = renderErrors(entries)
      edits.push({ at: initializer.end, end: initializer.end, text: `.errors(${map})` })
      errors.push(`export const ${id}Errors = ${map}`)
      errors.push(`export { ${id}Errors as ${JSON.stringify(routes.get(id))} }`)
    }
  }
  const missing = [...streamIds].filter((id) => !patchedStreams.has(id))
  if (missing.length) throw new Error(`No contract for event streams: ${missing.join(', ')}`)
  let orpc = source.orpc
  for (const { at, end, text } of edits.sort((left, right) => right.at - left.at))
    orpc = orpc.slice(0, at) + text + orpc.slice(end)
  const importErrors = imports.size
    ? `import { ${[...imports].sort().join(', ')} } from './zod.gen';\n`
    : ''
  if (streamIds.size) orpc = `import { eventIterator } from '@orpc/contract';\n${orpc}`
  return {
    orpc: importErrors + orpc,
    errors: imports.size
      ? `import * as z from 'zod';\n${errorSchemas(source.zod, imports)}${errors.join('\n')}\n`
      : 'export {}\n',
  }
}

async function generate(config: GenerationConfig, document: SwaggerDocument) {
  const [context] = await createClient({
    ...config,
    dryRun: true,
    logs: { file: false, level: 'silent' },
    // Hey API's clean step runs even in dry-run mode.
    output: {
      clean: false,
      entryFile: false,
      fileName: { suffix: '.gen' },
      path: '.contract-output',
    },
  })
  if (!context) throw new Error('The contract generator returned no output')
  const files = new Map(
    context.gen.render().map((file) => [file.path.split('/').at(-1), file.content]),
  )
  const file = (name: string) => {
    const content = files.get(`${name}.gen.ts`)
    if (content === undefined) throw new Error(`The contract generator omitted ${name}.gen.ts`)
    return content
  }
  return {
    links: sourceLinks(context, document),
    types: file('types'),
    zod: file('zod'),
    orpc: file('orpc'),
  }
}

const withoutImports = (source: string) =>
  parse(source).statements.filter((statement) => !ts.isImportDeclaration(statement))

/**
 * Joins the modules of a surface. Segments repeat identical types and schemas, which appear once.
 * Contract modules reuse internal names such as `get`, so each keeps its own function scope.
 */
function renderTypescript(
  parts: { generated: Generated; links: Map<string, string>; exports: string[] }[],
  extra = '',
): string {
  const output = [
    "import * as z from 'zod'",
    "import { eventIterator, oc } from '@orpc/contract'",
    'void eventIterator',
  ]
  const seen = new Map<string, string>()
  for (const { generated, links, exports } of parts) {
    for (const statement of [
      ...withoutImports(generated.types),
      ...withoutImports(generated.zod),
    ]) {
      const name = declaredName(statement)
      const text = statement.getText()
      if (name && seen.has(name)) {
        if (seen.get(name) !== text) throw new Error(`Contract segments disagree on ${name}`)
        continue
      }
      if (name) seen.set(name, text)
      output.push(`${links.get(name?.replace(/^type /, '') ?? '') ?? ''}${text}`)
    }
    const body = withoutImports(generated.orpc)
      .map((statement) => statement.getText().replace(/^export /, ''))
      .join('\n')
    output.push(
      `export const { ${exports.join(', ')} } = (() => {\n${body}\nreturn { ${exports.join(', ')} }\n})()`,
    )
  }
  return `${output.join('\n')}\n${extra}`
}

const runtimeModules = (generated: Generated, prefix = '') => ({
  [`${prefix}types.gen`]: generated.types,
  [`${prefix}zod.gen`]: generated.zod,
  [`${prefix}orpc.gen`]: generated.orpc,
  [`${prefix}errors.gen`]: generated.errors,
})

async function renderDocument(document: SwaggerDocument, streams: { operationId: string }[]) {
  const { links, ...files } = await generate(createApiConfig(document), document)
  return { links, generated: { ...files, ...completeContract(files, document, streams) } }
}

export async function renderConsole(
  consoleDocument: SwaggerDocument,
  fastDocument: SwaggerDocument,
): Promise<RenderedSurface> {
  const document = normalizeApiSwagger(
    mergeFastOpenApiConsoleSwagger(structuredClone(consoleDocument), structuredClone(fastDocument)),
  )
  const streams = getTypedEventStreamOperations(consoleDocument)
  const modules: Record<string, string> = {}
  const parts: Parameters<typeof renderTypescript>[0] = []
  const segments = [...groupConsolePaths(document)]
    .sort(([left], [right]) => left.localeCompare(right))
    .map(([segment, paths]) => ({
      directory: toKebabCase(segment),
      name: toCamelCase(segmentWords(segment)),
      paths,
    }))
  for (const { directory, name, paths } of segments) {
    const { links, generated } = await renderDocument(
      cloneDocumentWithPaths(document, paths),
      streams.filter(({ path }) => Object.hasOwn(paths, path)),
    )
    Object.assign(modules, runtimeModules(generated, `${directory}/`))
    parts.push({ generated, links, exports: [name] })
  }
  const names = segments.map(({ name }) => name).join(', ')
  modules['orpc.gen'] = `export const contractLoaders = {\n${segments
    .map(
      ({ directory, name }) =>
        `  ${name}: () => import('./${directory}/orpc.gen').then(({ ${name} }) => ({ ${name} })),`,
    )
    .join('\n')}\n}\n`
  modules['router.gen'] = [
    ...segments.map(({ directory, name }) => `import { ${name} } from './${directory}/orpc.gen'`),
    "import { contract as enterprise } from '@dify/contracts/enterprise/orpc.gen'",
    `export const consoleRouterContract = { enterprise, ${names} }\n`,
  ].join('\n')
  modules['errors.gen'] = segments
    .map(({ directory }) => `export * from './${directory}/errors.gen'\n`)
    .join('')
  return {
    modules,
    typescript: renderTypescript(
      parts,
      [
        "import { contract as enterprise } from '@dify/contracts/enterprise/orpc.gen'",
        `export const contract = { ${names} }`,
        'export const consoleRouterContract = { enterprise, ...contract }',
        'export declare const contractLoaders: { [Segment in keyof typeof contract]: () => Promise<Pick<typeof contract, Segment>> }',
        '',
      ].join('\n'),
    ),
  }
}

export async function renderApi(source: SwaggerDocument): Promise<RenderedSurface> {
  const { links, generated } = await renderDocument(
    normalizeApiSwagger(structuredClone(source)),
    getTypedEventStreamOperations(source),
  )
  return renderSingle(generated, links)
}

export async function renderEnterprise(document: SwaggerDocument): Promise<RenderedSurface> {
  const { links, ...files } = await generate(createEnterpriseConfig(document), document)
  return renderSingle({ ...files, errors: 'export {}\n' }, links)
}

function renderSingle(generated: Generated, links: Map<string, string>): RenderedSurface {
  const exports = [...generated.orpc.matchAll(/^export const (\w+)/gm)].map(([, name]) => name!)
  return {
    modules: runtimeModules(generated),
    typescript: renderTypescript([{ generated, links, exports }]),
  }
}
