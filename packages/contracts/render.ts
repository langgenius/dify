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
import { internalName } from './declarations.ts'
import { createEnterpriseConfig } from './enterprise-generation.ts'
import { typedEventStreamOperationIds } from './event-streams.ts'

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
  /** What each runtime module exports, as names of `typescript` and other declarations. */
  exports: Record<string, ModuleExports>
}

type ModuleExports = {
  names: string[]
  /** Statements that can read `typescript` as `surface`. */
  declarations?: string
}

type Generated = { types: string; zod: string; orpc: string; errors: string }

type Declaration = { name?: string; text: string; link?: string }

/** Everything a surface needs from one generated document, as plain data that can be cached. */
export type RenderedDocument = {
  generated: Generated
  types: Declaration[]
  zod: Declaration[]
  contract: string
}

type RenderDocument = (document: SwaggerDocument) => Promise<RenderedDocument>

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

/** The operation that a generated contract calls. */
const readRoute = (expression: ts.Expression) => {
  let current: ts.Node = expression
  while (ts.isCallExpression(current) && ts.isPropertyAccessExpression(current.expression)) {
    const options = current.arguments[0]
    if (
      current.expression.name.text === 'route' &&
      options &&
      ts.isObjectLiteralExpression(options)
    ) {
      const values = new Map<string, string>()
      for (const property of options.properties)
        if (ts.isPropertyAssignment(property) && ts.isStringLiteral(property.initializer))
          values.set(property.name.getText(), property.initializer.text)
      const id = values.get('operationId')
      return id ? { id, name: `${values.get('method')} ${values.get('path')}` } : undefined
    }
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

const noErrors = 'export {}\n'

/** Adds what `@hey-api/openapi-ts` cannot express: typed SSE outputs and documented errors. */
function completeContract(
  source: { orpc: string; zod: string },
  document: SwaggerDocument,
): Pick<Generated, 'orpc' | 'errors'> {
  const errorMaps = orpcErrorMaps(document)
  const zodName = zodNames(source.zod)
  const streamIds = new Set(typedEventStreamOperationIds(document))
  const patchedStreams = new Set<string>()
  const imports = new Set<string>()
  const edits: { at: number; end: number; text: string }[] = []
  const errors: string[] = []
  const errorNames = new Set<string>()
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
      const route = initializer && readRoute(initializer)
      if (!route) continue
      const { id } = route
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
      const entries = errorMaps.get(route.name)
      if (!entries) continue
      const map = renderErrors(entries)
      edits.push({ at: initializer.end, end: initializer.end, text: `.errors(${map})` })
      // Routes that differ only in punctuation, such as a deprecated spelling, share an id.
      const name = `${id}Errors${errorNames.has(id) ? errors.length : ''}`
      errorNames.add(id)
      errors.push(`const ${name} = ${map}`)
      errors.push(`export { ${name} as ${JSON.stringify(route.name)} }`)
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
      : noErrors,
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

const statementText = (statement: ts.Statement) => statement.getText().replace(/^export /, '')

/** Reads the generated modules once, because parsing them takes a good part of the rendering. */
function readDocument(generated: Generated, links: Map<string, string>): RenderedDocument {
  const declarations = (source: string) =>
    withoutImports(source).map((statement): Declaration => {
      const name = declaredName(statement)
      return {
        name,
        text: statementText(statement),
        link: name && links.get(name.replace(/^type /, '')),
      }
    })
  return {
    generated,
    types: declarations(generated.types),
    zod: declarations(generated.zod),
    contract: withoutImports(generated.orpc).map(statementText).join('\n'),
  }
}

/**
 * Joins the modules of a surface. Segments repeat identical types and schemas, which appear once.
 * Contract modules reuse internal names such as `get`, so each keeps its own function scope.
 */
function renderTypescript(
  parts: { document: RenderedDocument; exports: string[] }[],
  extra = '',
  extraNames: string[] = [],
): string {
  const output = [
    "import * as z from 'zod'",
    "import { eventIterator, oc } from '@orpc/contract'",
    'void eventIterator',
  ]
  const seen = new Map<string, string>()
  for (const { document, exports } of parts) {
    for (const { name, text, link = '' } of [...document.types, ...document.zod]) {
      if (name && seen.has(name)) {
        if (seen.get(name) !== text) throw new Error(`Contract segments disagree on ${name}`)
        continue
      }
      if (name) {
        seen.set(name, text)
      }
      output.push(`${link}${text}`)
    }
    output.push(
      `const { ${exports.join(', ')} } = (() => {\n${document.contract}\nreturn { ${exports.join(', ')} }\n})()`,
    )
  }
  const names = [...seen.keys(), ...parts.flatMap(({ exports }) => exports), ...extraNames]
  const list = names
    // A name that is also a value exports its type with it.
    .filter((name) => !(name.startsWith('type ') && seen.has(name.slice(5))))
    .map((name) => `${name} as ${internalName(name.replace(/^type /, ''))}`)
    .join(', ')
  return `${output.join('\n')}\n${extra}export { ${list} }\n`
}

const runtimeModules = (generated: Generated, prefix = '') => ({
  [`${prefix}types.gen`]: generated.types,
  [`${prefix}zod.gen`]: generated.zod,
  [`${prefix}orpc.gen`]: generated.orpc,
  [`${prefix}errors.gen`]: generated.errors,
})

/** Generated contracts also export their internal steps, such as `get` and `byTagId`. */
const keepExports = (source: string, names: string[]) =>
  source.replace(/^export (?=const (\w+))/gm, (keyword, name: string) =>
    names.includes(name) ? keyword : '',
  )

const exportedNames = (declarations: Declaration[]) => [
  ...new Set(declarations.flatMap(({ name }) => name?.replace(/^type /, '') ?? [])),
]

/** Generated error maps are named after their operation, such as `"POST /pets"`. */
const errorExports = (sources: string[]): ModuleExports => {
  const operations = sources.flatMap((source) =>
    [...source.matchAll(/^export \{ \w+ as (".+") \}$/gm)].map(([, name]) => name!),
  )
  return {
    names: [],
    declarations: operations.length
      ? `const errors: import('@orpc/contract').ErrorMap\nexport { ${operations
          .map((name) => `errors as ${name}`)
          .join(', ')} }`
      : undefined,
  }
}

const moduleExports = (document: RenderedDocument, orpc: ModuleExports, prefix = '') => ({
  [`${prefix}types.gen`]: { names: exportedNames(document.types) },
  [`${prefix}zod.gen`]: { names: exportedNames(document.zod) },
  [`${prefix}orpc.gen`]: orpc,
  [`${prefix}errors.gen`]: errorExports([document.generated.errors]),
})

export const renderDocument: RenderDocument = async (document) => {
  const { links, ...files } = await generate(createApiConfig(document), document)
  return readDocument({ ...files, ...completeContract(files, document) }, links)
}

export async function renderConsole(
  consoleDocument: SwaggerDocument,
  fastDocument: SwaggerDocument,
  render = renderDocument,
): Promise<RenderedSurface> {
  const document = normalizeApiSwagger(
    mergeFastOpenApiConsoleSwagger(structuredClone(consoleDocument), structuredClone(fastDocument)),
  )
  const modules: Record<string, string> = {}
  const exports: RenderedSurface['exports'] = {}
  const parts: Parameters<typeof renderTypescript>[0] = []
  const segments = [...groupConsolePaths(document)]
    .sort(([left], [right]) => left.localeCompare(right))
    .map(([segment, paths]) => ({
      directory: toKebabCase(segment),
      name: toCamelCase(segmentWords(segment)),
      paths,
    }))
  for (const { directory, name, paths } of segments) {
    const segment = await render(cloneDocumentWithPaths(document, paths))
    const { generated } = segment
    Object.assign(
      modules,
      runtimeModules(
        { ...generated, orpc: keepExports(generated.orpc, [name, 'contract']) },
        `${directory}/`,
      ),
    )
    Object.assign(
      exports,
      moduleExports(
        segment,
        {
          names: [name],
          declarations: `export const contract: Pick<(typeof surface)[${internalName('contract')}], '${name}'>`,
        },
        `${directory}/`,
      ),
    )
    parts.push({ document: segment, exports: [name] })
  }
  const names = segments.map(({ name }) => name).join(', ')
  modules['orpc.gen'] = `export const contractLoaders = {\n${segments
    .map(
      ({ directory, name }) =>
        `  ${name}: () => import('./${directory}/orpc.gen').then(({ ${name} }) => ({ ${name} })),`,
    )
    .join('\n')}\n}\n`
  modules['orpc.gen'] += `export const errorLoaders = {\n${segments
    .filter(({ directory }) => modules[`${directory}/errors.gen`] !== noErrors)
    .map(({ directory, name }) => `  ${name}: () => import('./${directory}/errors.gen'),`)
    .join('\n')}\n}\n`
  modules['router.gen'] = [
    ...segments.map(({ directory, name }) => `import { ${name} } from './${directory}/orpc.gen'`),
    "import { contract as enterprise } from '@dify/contracts/enterprise/orpc.gen'",
    `export const consoleRouterContract = { enterprise, ${names} }\n`,
  ].join('\n')
  modules['errors.gen'] = segments
    .map(({ directory }) => `export * from './${directory}/errors.gen'\n`)
    .join('')
  exports['orpc.gen'] = { names: ['contractLoaders', 'errorLoaders'] }
  exports['router.gen'] = { names: ['consoleRouterContract'] }
  exports['errors.gen'] = errorExports(
    segments.map(({ directory }) => modules[`${directory}/errors.gen`]!),
  )
  return {
    modules,
    exports,
    typescript: renderTypescript(
      parts,
      [
        "import { contract as enterprise } from '@dify/contracts/enterprise/orpc.gen'",
        `const contract = { ${names} }`,
        'const consoleRouterContract = { enterprise, ...contract }',
        "declare const errorLoaders: { [Segment in keyof typeof contract]?: () => Promise<Record<string, import('@orpc/contract').ErrorMap>> }",
        'declare const contractLoaders: { [Segment in keyof typeof contract]: () => Promise<Pick<typeof contract, Segment>> }',
        '',
      ].join('\n'),
      ['contract', 'consoleRouterContract', 'errorLoaders', 'contractLoaders'],
    ),
  }
}

export async function renderApi(
  source: SwaggerDocument,
  render = renderDocument,
): Promise<RenderedSurface> {
  return renderSingle(await render(normalizeApiSwagger(structuredClone(source))))
}

export async function renderEnterprise(document: SwaggerDocument): Promise<RenderedSurface> {
  const { links, ...files } = await generate(createEnterpriseConfig(document), document)
  return renderSingle(readDocument({ ...files, errors: noErrors }, links))
}

function renderSingle(document: RenderedDocument): RenderedSurface {
  const { generated } = document
  const exports = [...generated.orpc.matchAll(/^export const (\w+)/gm)].map(([, name]) => name!)
  return {
    modules: runtimeModules(generated),
    exports: moduleExports(document, { names: exports }),
    typescript: renderTypescript([{ document, exports }]),
  }
}
