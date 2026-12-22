import type { OperationDescriptor } from '../operation.js'
import type { operationConfig } from './operation-config.js'

export type RouterNode = {
  children: Map<string, RouterNode>
  methods: Map<string, OperationDescriptor>
}

function memberName(segment: string): string {
  const param = /^\{([^}]+)\}$/.exec(segment)
  const words = (param?.[1] ?? segment)
    .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
    .split(/[^a-z0-9]+/i)
    .filter(Boolean)
  if (param) words.unshift('by')
  return words
    .map((word, index) =>
      index ? word[0]!.toUpperCase() + word.slice(1) : word[0]!.toLowerCase() + word.slice(1),
    )
    .join('')
}

export function createRouter(operations: Map<string, OperationDescriptor>): RouterNode {
  const root: RouterNode = { children: new Map(), methods: new Map() }
  for (const operation of operations.values()) {
    if (operation.clientPath) continue
    let node = root
    const segments = operation.path.split(/[/:]/).filter(Boolean)
    for (const segment of segments.length ? segments : ['root']) {
      if (!node.children.has(segment))
        node.children.set(segment, { children: new Map(), methods: new Map() })
      node = node.children.get(segment)!
    }
    if (node.methods.has(operation.method))
      throw new Error(`Routes normalize to the same client member: ${operation.path}`)
    node.methods.set(operation.method, operation)
  }
  function normalize(node: RouterNode): RouterNode {
    const children = new Map<string, RouterNode>()
    // Literal camelCase wins, then kebab-case precedes legacy underscore aliases.
    const ordered = [...node.children].sort(
      ([a], [b]) =>
        Number(b === memberName(b)) - Number(a === memberName(a)) || (a < b ? -1 : a > b ? 1 : 0),
    )
    for (const [raw, child] of ordered) {
      let key = memberName(raw)
      if (children.has(key)) key = raw
      if (!key || children.has(key) || node.methods.has(key))
        throw new Error(`Route namespace collides with an existing member: ${raw}`)
      if (key === 'key')
        throw new Error('Route segment "key" conflicts with the query key() helper')
      children.set(key, normalize(child))
    }
    return { children, methods: node.methods }
  }
  const normalized = normalize(root)
  for (const operation of operations.values()) {
    if (!operation.clientPath) continue
    let node = normalized
    for (const member of operation.clientPath.slice(0, -1)) {
      if (node.methods.has(member))
        throw new Error(`Client path collides with an operation: ${operation.clientPath.join('.')}`)
      if (!node.children.has(member))
        node.children.set(member, { children: new Map(), methods: new Map() })
      node = node.children.get(member)!
    }
    const member = operation.clientPath.at(-1)!
    if (node.children.has(member) || node.methods.has(member))
      throw new Error(`Duplicate client path: ${operation.clientPath.join('.')}`)
    node.methods.set(member, operation)
  }
  return normalized
}

export const routerQuery = '?openapi-router='
export const queryQuery = '?openapi-query='
export const errorsQuery = '?openapi-errors='

export function moduleQuery(id: string) {
  return id.includes(errorsQuery) ? errorsQuery : id.includes(queryQuery) ? queryQuery : routerQuery
}

export function routerModuleId(
  fileName: string,
  path: string[],
  query: boolean | 'errors' = false,
): string {
  const marker = query === 'errors' ? errorsQuery : query ? queryQuery : routerQuery
  return `${fileName}${fileName.includes('?') ? marker.replace('?', '&') : marker}${encodeURIComponent(JSON.stringify(path))}`
}

/**
 * Namespaces only re-export. Each operation and `key` helper has its own ESM module, so using one
 * member links to that module alone, not to its siblings or child namespaces.
 */
export function routerModule(
  root: RouterNode,
  fileName: string,
  path: string[],
  query: boolean | 'errors' = false,
  runtimeModule?: string,
  configs?: {
    queries: ReturnType<typeof operationConfig>
    errors: ReturnType<typeof operationConfig>
  },
  resolveModule: (file: string) => string = (file) => file,
): string {
  let node = root
  let member: string | undefined
  for (const [index, key] of path.entries()) {
    const child = node.children.get(key)
    if (child) node = child
    else if (index === path.length - 1 && (node.methods.has(key) || (query && key === 'key')))
      member = key
    else throw new Error(`Unknown virtual router path: ${path.join('.')}`)
  }
  if (member === undefined) {
    if (query === 'errors') throw new Error('Unknown operation error module')
    const members = [...(query ? ['key'] : []), ...node.methods.keys()].map(
      (name) =>
        `export { member as ${JSON.stringify(name)} } from ${JSON.stringify(routerModuleId(fileName, [...path, name], query))};\n`,
    )
    const namespaces = [...node.children.keys()].map(
      (name) =>
        `export * as ${JSON.stringify(name)} from ${JSON.stringify(routerModuleId(fileName, [...path, name], query))};\n`,
    )
    return [...members, ...namespaces].join('')
  }
  const importRuntime = runtimeModule
    ? `import runtime from ${JSON.stringify(runtimeModule)};\n`
    : ''
  const runtime = runtimeModule ? 'runtime' : 'undefined'
  const operation = node.methods.get(member)
  if (!operation)
    return `import { createQueryKey } from "@dify/openapi-content-mapper/query-runtime";\n${importRuntime}export const member = /* @__PURE__ */ createQueryKey(${JSON.stringify(path.slice(0, -1))}, ${runtime});\n`
  const key = `${operation.method.toUpperCase()} ${operation.path}`
  const errors = configs?.errors
  const queries = configs?.queries
  if (query === 'errors') {
    if (!errors?.file) throw new Error('Unknown operation error module')
    return `export { ${JSON.stringify(key)} as errors } from ${JSON.stringify(resolveModule(errors.file))};\n`
  }
  let text = query
    ? 'import { createQueryOperation } from "@dify/openapi-content-mapper/query-runtime";\n'
    : 'import { invokeRpcOperation } from "@dify/openapi-content-mapper/runtime";\n'
  text += importRuntime
  let errorHandler = 'undefined'
  let defaults = 'undefined'
  if (errors?.file && errors.names.has(key)) {
    errorHandler = 'errorHandler'
    text += `import { createErrorHandler } from "@dify/openapi-content-mapper/errors";\n`
    text += `const errorHandler = /* @__PURE__ */ createErrorHandler(async () => { const { errors } = await import(${JSON.stringify(routerModuleId(fileName, path, 'errors'))}); return errors; });\n`
  }
  if (query && queries?.file && queries.names.has(key)) {
    defaults = 'defaults'
    text += `import { ${JSON.stringify(key)} as defaults } from ${JSON.stringify(resolveModule(queries.file))};\n`
  }
  const descriptor = JSON.stringify(operation)
  return `${text}export const member = ${
    query
      ? `/* @__PURE__ */ createQueryOperation(${descriptor}, ${JSON.stringify(path)}, ${runtime}, ${defaults}, ${errorHandler})`
      : `(input, options) => invokeRpcOperation(${descriptor}, input, options, ${runtime}, ${errorHandler})`
  };\n`
}

/**
 * One module for the whole document. Development servers and test runners do not tree-shake, so
 * per-namespace modules would only add thousands of requests or module evaluations.
 */
export function singleModule(
  root: RouterNode,
  runtimeModule: string | undefined,
  configs: {
    queries: ReturnType<typeof operationConfig>
    errors: ReturnType<typeof operationConfig>
  },
): string {
  type Tree = { [member: string]: Tree | OperationDescriptor[] }
  const serialize = (node: RouterNode): Tree =>
    Object.fromEntries<Tree | OperationDescriptor[]>([
      ...[...node.methods].map(([name, operation]): [string, Tree | OperationDescriptor[]] => [
        name,
        [operation],
      ]),
      ...[...node.children].map(([name, child]): [string, Tree] => [name, serialize(child)]),
    ])
  const { queries, errors } = configs
  return [
    'import { createApiNamespace, createQueryNamespace } from "@dify/openapi-content-mapper/single-module";',
    runtimeModule
      ? `import runtime from ${JSON.stringify(runtimeModule)};`
      : 'const runtime = undefined;',
    queries.file
      ? `import * as defaults from ${JSON.stringify(queries.file)};`
      : 'const defaults = {};',
    `const errors = ${
      errors.file
        ? `{ names: new Set(${JSON.stringify([...errors.names])}), load: () => import(${JSON.stringify(errors.file)}) }`
        : 'undefined'
    };`,
    `const tree = ${JSON.stringify(serialize(root))};`,
    'export const api = createApiNamespace(tree, { runtime, errors });',
    'export const query = createQueryNamespace(tree, { runtime, defaults, errors });',
    '',
  ].join('\n')
}
