import type { RouteManifestNode } from '../../../app/routes/handle.ts'
import path from 'node:path'

export type ModuleDependencies = { static: Set<string>; dynamic: Set<string> }
export type ModuleLocation = { environment: string; moduleId: string }
export type AnalyzedRoute = {
  readonly route: string
  readonly page: string
  readonly shared?: readonly string[]
}
type NamespaceSources = {
  namespace: string
  sources: string[]
  dependencyPaths?: number[]
}
export type RouteNamespaceReport = {
  route: string
  page: string
  namespaces: string[]
  unknownNamespaceSources?: string[]
  groups: Record<'page' | 'shared' | 'lazy', NamespaceSources[]>
}

function joinRoutePath(parentPath: string, segment?: string): string {
  if (!segment) return parentPath || '/'
  const normalizedParent = parentPath === '/' ? '' : parentPath.replace(/\/+$/, '')
  const normalizedSegment = segment.replace(/^\/+/, '')
  return `${normalizedParent}/${normalizedSegment}`
}

/**
 * Flattens a React Router Data Mode `RouteManifestNode` tree into concrete `(route, page, shared)`
 * entries so i18n route analysis derives exact URLs and ancestor layout/sidebar boundaries from
 * `*.routes.ts` instead of inferring Next.js-style paths from directory names.
 */
export function routesFromManifest(
  nodes: readonly RouteManifestNode[],
  rootShared: readonly string[] = [],
): AnalyzedRoute[] {
  const result: AnalyzedRoute[] = []

  const visit = (
    list: readonly RouteManifestNode[],
    parentPath: string,
    ancestorShared: readonly string[],
  ) => {
    for (const node of list) {
      const currentPath = node.index ? parentPath || '/' : joinRoutePath(parentPath, node.path)
      const preloads = node.preloadModules ?? []
      if (node.children) {
        visit(node.children, currentPath, [...ancestorShared, ...preloads])
        continue
      }
      const [page, ...extraShared] = preloads
      if (!page) continue
      result.push({
        route: currentPath,
        page,
        shared: Array.from(new Set([...ancestorShared, ...extraShared])),
      })
    }
  }

  visit(nodes, '', rootShared)
  return result
}

export function validateRouteNamespaces(
  routes: readonly RouteNamespaceReport[],
  getDeclaredNamespaces: (route: string) => readonly string[] | undefined,
  strictNamespaces = false,
) {
  const violations: string[] = []
  for (const report of routes) {
    const declared = getDeclaredNamespaces(report.route)
    if (declared === undefined) continue
    const missing = report.namespaces.filter((namespace) => !declared.includes(namespace))
    const unknown = strictNamespaces ? (report.unknownNamespaceSources ?? []) : []
    if (!missing.length && !unknown.length) continue
    violations.push(
      `  ${report.route} (${report.page})`,
      `    Declared: ${declared.join(', ') || '(none)'}`,
    )
    for (const source of unknown) violations.push(`    Cannot verify namespace usage: ${source}`)
    for (const namespace of missing) {
      violations.push(`    Undeclared namespace: ${namespace}`)
      for (const [group, entries] of Object.entries(report.groups)) {
        for (const source of entries.find((entry) => entry.namespace === namespace)?.sources ?? [])
          violations.push(`      [${group}] ${source}`)
      }
    }
  }
  if (violations.length) {
    throw new Error(
      [
        'Route namespace declarations do not cover statically detected usage:',
        ...violations,
        'Remove the dependency or update the route namespace declaration after reviewing its usage.',
        'Includes shared ancestor boundaries and dynamic imports; inspect the reported sources before changing declarations.',
      ].join('\n'),
    )
  }
}

// Use resolved build edges (including virtual modules), not an independent
// resolver which could disagree with aliases, exports or environment conditions.
export function analyzeRouteNamespaces(
  root: string,
  dependencies: ReadonlyMap<string, ModuleDependencies>,
  usage: ReadonlyMap<string, ReadonlySet<string>>,
  options: {
    routes: readonly AnalyzedRoute[]
    sourcePath?: (id: string) => string
    entries?: ReadonlySet<string>
    unknownNamespaces?: ReadonlySet<string>
    recordPath?: (id: string, parent: number | null) => number
  },
): RouteNamespaceReport[] {
  const sourcePath = (id: string) => (options.sourcePath?.(id) ?? id).split('?')[0]!
  const normalizedRoot = root.replaceAll('\\', '/').replace(/\/+$/, '')
  const byRelativePath = new Map<string, string[]>()
  for (const file of usage.keys()) {
    if (options.entries && !options.entries.has(file)) continue
    const rel = path.posix.relative(normalizedRoot, sourcePath(file))
    if (rel.startsWith('..') && !rel.startsWith('../packages/extensions/')) continue
    const list = byRelativePath.get(rel) ?? []
    list.push(file)
    byRelativePath.set(rel, list)
  }

  const reachability = new Map<
    string,
    { modules: Set<string>; parents: Map<string, string | null> }
  >()

  function reachable(entries: string[], includeDynamic: boolean, cache = false) {
    const key = JSON.stringify([includeDynamic, [...entries].sort()])
    const cached = cache && reachability.get(key)
    if (cached) return cached
    const visited = new Set<string>()
    const pending = [...entries]
    const parents = new Map<string, string | null>(entries.map((id) => [id, null]))
    for (let cursor = 0; cursor < pending.length; cursor++) {
      const id = pending[cursor]!
      if (visited.has(id)) continue
      visited.add(id)
      const imports = dependencies.get(id)
      for (const dependency of [
        ...(imports?.static ?? []),
        ...(includeDynamic ? (imports?.dynamic ?? []) : []),
      ]) {
        if (parents.has(dependency)) continue
        parents.set(dependency, id)
        pending.push(dependency)
      }
    }
    const result = { modules: visited, parents }
    if (cache) reachability.set(key, result)
    return result
  }

  function sources(modules: Set<string>, parents: Map<string, string | null>): NamespaceSources[] {
    const paths = new Map<string, Set<number>>()
    const recorded = new Map<string, number>()
    function recordPath(id: string): number {
      const existing = recorded.get(id)
      if (existing !== undefined) return existing
      const parent = parents.get(id)
      const index = options.recordPath!(id, parent ? recordPath(parent) : null)
      recorded.set(id, index)
      return index
    }
    const byNamespace = new Map<string, Set<string>>()
    for (const id of modules) {
      for (const namespace of usage.get(id) ?? []) {
        const files = byNamespace.get(namespace) ?? new Set<string>()
        files.add(path.posix.relative(normalizedRoot, sourcePath(id)))
        byNamespace.set(namespace, files)
        if (options.recordPath) {
          const entries = paths.get(namespace) ?? new Set<number>()
          entries.add(recordPath(id))
          paths.set(namespace, entries)
        }
      }
    }
    return [...byNamespace]
      .sort(([a], [b]) => a.localeCompare(b))
      .map(([namespace, files]) => ({
        namespace,
        sources: [...files].sort(),
        ...(options.recordPath ? { dependencyPaths: [...(paths.get(namespace) ?? [])] } : {}),
      }))
  }

  const reports: RouteNamespaceReport[] = []
  const sortedRoutes = [...options.routes].sort(
    (a, b) => a.route.localeCompare(b.route) || a.page.localeCompare(b.page),
  )

  for (const entry of sortedRoutes) {
    const pageEntries = byRelativePath.get(entry.page) ?? []
    if (pageEntries.length === 0) continue
    const sharedEntries = (entry.shared ?? []).flatMap((rel) => byRelativePath.get(rel) ?? [])

    const pageModules = reachable(pageEntries, false)
    const sharedModules = reachable(sharedEntries, false, true)
    const mainModules = reachable([...pageEntries, ...sharedEntries], true)
    const lazyModules = new Set(
      [...mainModules.modules].filter(
        (id) => !pageModules.modules.has(id) && !sharedModules.modules.has(id),
      ),
    )
    const groups = {
      page: sources(pageModules.modules, pageModules.parents),
      shared: sources(sharedModules.modules, sharedModules.parents),
      lazy: sources(lazyModules, mainModules.parents),
    }
    const namespaces = new Set(
      Object.values(groups).flatMap((group) => group.map((item) => item.namespace)),
    )
    reports.push({
      route: entry.route,
      page: entry.page,
      namespaces: [...namespaces].sort(),
      groups,
      ...(options.unknownNamespaces
        ? {
            unknownNamespaceSources: [
              ...new Set(
                [...mainModules.modules]
                  .filter((id) => options.unknownNamespaces!.has(id))
                  .map((id) => path.posix.relative(normalizedRoot, sourcePath(id))),
              ),
            ].sort(),
          }
        : {}),
    })
  }

  return reports
}

export type EnvironmentUsage = {
  dependencies: ReadonlyMap<string, ModuleDependencies>
  usage: ReadonlyMap<string, ReadonlySet<string>>
  clientReferences: ReadonlySet<string>
  unknownNamespaces?: ReadonlySet<string>
}

export function analyzeEnvironmentRoutes(
  root: string,
  environments: ReadonlyMap<string, EnvironmentUsage>,
  routes: readonly AnalyzedRoute[],
) {
  const modules: ModuleLocation[] = []
  const moduleIndexes = new Map<string, number>()
  const paths: [module: number, parent: number | null][] = []
  const pathIndexes = new Map<string, number>()
  function recordPath(id: string, parent: number | null) {
    let module = moduleIndexes.get(id)
    if (module === undefined) {
      const [environment, moduleId] = JSON.parse(id) as [string, string]
      module = modules.length
      modules.push({ environment, moduleId })
      moduleIndexes.set(id, module)
    }
    const key = `${module}:${parent}`
    let index = pathIndexes.get(key)
    if (index === undefined) {
      index = paths.length
      paths.push([module, parent])
      pathIndexes.set(key, index)
    }
    return index
  }
  const key = (environment: string, id: string) => JSON.stringify([environment, id])
  const sourcePaths = new Map<string, string>()
  const dependencies = new Map<string, ModuleDependencies>()
  const usage = new Map<string, ReadonlySet<string>>()
  const unknownNamespaces = new Set<string>()
  for (const [environment, graph] of environments) {
    for (const id of graph.unknownNamespaces ?? []) unknownNamespaces.add(key(environment, id))
    for (const [id, namespaces] of graph.usage) {
      const identity = key(environment, id)
      usage.set(identity, namespaces)
      sourcePaths.set(identity, id)
    }
    for (const [id, edges] of graph.dependencies) {
      const identity = key(environment, id)
      sourcePaths.set(identity, id)
      const imports = {
        static: new Set([...edges.static].map((id) => key(environment, id))),
        dynamic: new Set([...edges.dynamic].map((id) => key(environment, id))),
      }
      // RSC imports a client reference stub. Only this explicit boundary may
      // cross into the corresponding SSR and browser implementations.
      if (environment === 'rsc' && graph.clientReferences.has(id)) {
        for (const target of ['ssr', 'client']) {
          if (environments.get(target)?.usage.has(id)) imports.static.add(key(target, id))
        }
      }
      dependencies.set(identity, imports)
    }
  }
  const reports = new Map<string, RouteNamespaceReport>()
  for (const [environment, graph] of environments) {
    const entries = new Set([...graph.usage.keys()].map((id) => key(environment, id)))
    for (const report of analyzeRouteNamespaces(root, dependencies, usage, {
      routes,
      entries,
      sourcePath: (id) => sourcePaths.get(id) ?? id,
      recordPath,
      unknownNamespaces,
    })) {
      const reportKey = `${report.route}\0${report.page}`
      const previous = reports.get(reportKey)
      if (!previous) {
        reports.set(reportKey, report)
        continue
      }
      previous.unknownNamespaceSources = [
        ...new Set([
          ...(previous.unknownNamespaceSources ?? []),
          ...(report.unknownNamespaceSources ?? []),
        ]),
      ].sort()
      previous.namespaces = [...new Set([...previous.namespaces, ...report.namespaces])].sort()
      for (const group of ['page', 'shared', 'lazy'] as const) {
        const byNamespace = new Map<string, Set<string>>()
        const paths = new Map<string, Set<number>>()
        for (const item of [...previous.groups[group], ...report.groups[group]]) {
          const chains = paths.get(item.namespace) ?? new Set<number>()
          for (const chain of item.dependencyPaths ?? []) chains.add(chain)
          paths.set(item.namespace, chains)
          const sources = byNamespace.get(item.namespace) ?? new Set<string>()
          for (const source of item.sources) sources.add(source)
          byNamespace.set(item.namespace, sources)
        }
        previous.groups[group] = [...byNamespace]
          .sort(([a], [b]) => a.localeCompare(b))
          .map(([namespace, sources]) => ({
            namespace,
            sources: [...sources].sort(),
            dependencyPaths: [...(paths.get(namespace) ?? [])],
          }))
      }
    }
  }
  return {
    routes: [...reports.values()].sort(
      (a, b) => a.route.localeCompare(b.route) || a.page.localeCompare(b.page),
    ),
    modules,
    paths,
  }
}
