import type { Plugin } from 'vite'
import type {
  I18nPreloadKind,
  RouteManifest,
  RouteManifestNode,
  StartupShellPolicy,
} from '../../app/routes/handle.ts'
import type { DifyExtensionId, ExtensionPackageMeta } from '../../extensions/catalog.ts'
import fs from 'node:fs'
import path from 'node:path'
import ts from 'typescript'
import { normalizePath } from 'vite'
import { discoverExtensionPackages, resolveEnabledExtensionIds } from '../../extensions/catalog.ts'

const VIRTUAL_ID = 'virtual:dify-route-manifest'
const RESOLVED_ID = `\0${VIRTUAL_ID}`
const SOURCE_EXTENSIONS = ['.tsx', '.ts', '/index.tsx', '/index.ts']

const ALLOWED_ROUTE_SPREAD_CALLS = new Set(['namespacesLoader', 'pageDataLoader', 'redirectRoute'])
const ALLOWED_ROUTE_SPREAD_IDENTIFIERS = new Set([
  'accountLoader',
  'consoleLoader',
  'systemFeaturesLoader',
  'translationsLoader',
])
const ALLOWED_ROUTE_ARRAY_WRAPPERS = new Set(['withConsoleErrorBoundary'])
const VALID_STARTUP_SHELLS = new Set(['auth', 'main', 'detail', 'none'])
const VALID_STARTUP_KEYS = new Set(['shell', 'panel', 'requireSession', 'agentV2Only'])
const VALID_I18N_PRELOADS = new Set(['bundle', 'none'])

type ParsedModule = {
  filePath: string
  sourceFile: ts.SourceFile
  imports: Map<string, { specifier: string; importedName: string }>
  declarations: Map<string, ts.Expression>
}

function formatLocation(projectRoot: string, mod: ParsedModule, node: ts.Node): string {
  const { line, character } = mod.sourceFile.getLineAndCharacterOfPosition(
    node.getStart(mod.sourceFile),
  )
  const rel = path.relative(projectRoot, mod.filePath).replaceAll('\\', '/')
  return `${rel}:${line + 1}:${character + 1}`
}

function unwrapExpression(expr: ts.Expression): ts.Expression {
  let current = expr
  for (;;) {
    if (
      ts.isParenthesizedExpression(current) ||
      ts.isAsExpression(current) ||
      ts.isSatisfiesExpression(current) ||
      ts.isNonNullExpression(current)
    ) {
      current = current.expression
      continue
    }
    return current
  }
}

function resolveModuleFile(projectRoot: string, fromFile: string, specifier: string): string {
  const basePath = specifier.startsWith('@/')
    ? path.join(projectRoot, specifier.slice(2))
    : specifier.startsWith('.')
      ? path.resolve(path.dirname(fromFile), specifier)
      : undefined
  if (!basePath) {
    throw new Error(`Unsupported route import specifier "${specifier}" in ${fromFile}`)
  }

  if (fs.existsSync(basePath) && fs.statSync(basePath).isFile()) return basePath
  for (const ext of SOURCE_EXTENSIONS) {
    const candidate = `${basePath}${ext}`
    if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) return candidate
  }
  throw new Error(`Could not resolve route module "${specifier}" from ${fromFile}`)
}

function parseModule(filePath: string): ParsedModule {
  const code = fs.readFileSync(filePath, 'utf8')
  const sourceFile = ts.createSourceFile(filePath, code, ts.ScriptTarget.Latest, true)
  const imports = new Map<string, { specifier: string; importedName: string }>()
  const declarations = new Map<string, ts.Expression>()

  for (const stmt of sourceFile.statements) {
    if (ts.isImportDeclaration(stmt) && ts.isStringLiteral(stmt.moduleSpecifier)) {
      const specifier = stmt.moduleSpecifier.text
      const clause = stmt.importClause
      if (clause?.namedBindings && ts.isNamedImports(clause.namedBindings)) {
        for (const element of clause.namedBindings.elements) {
          imports.set(element.name.text, {
            specifier,
            importedName: element.propertyName?.text ?? element.name.text,
          })
        }
      }
    } else if (ts.isVariableStatement(stmt)) {
      for (const decl of stmt.declarationList.declarations) {
        if (ts.isIdentifier(decl.name) && decl.initializer) {
          declarations.set(decl.name.text, decl.initializer)
        }
      }
    }
  }

  return { filePath, sourceFile, imports, declarations }
}

function getPropertyKey(prop: ts.ObjectLiteralElementLike): string | undefined {
  if (!ts.isPropertyAssignment(prop) && !ts.isShorthandPropertyAssignment(prop)) return undefined
  if (ts.isIdentifier(prop.name)) return prop.name.text
  if (ts.isStringLiteral(prop.name)) return prop.name.text
  return undefined
}

function getStringLiteral(
  projectRoot: string,
  mod: ParsedModule,
  expr: ts.Expression,
  label: string,
): string {
  const unwrapped = unwrapExpression(expr)
  if (ts.isStringLiteral(unwrapped) || ts.isNoSubstitutionTemplateLiteral(unwrapped))
    return unwrapped.text
  throw new Error(
    `Expected string literal for ${label} at ${formatLocation(projectRoot, mod, unwrapped)}`,
  )
}

function getBooleanLiteral(
  projectRoot: string,
  mod: ParsedModule,
  expr: ts.Expression,
  label: string,
): boolean {
  const unwrapped = unwrapExpression(expr)
  if (unwrapped.kind === ts.SyntaxKind.TrueKeyword) return true
  if (unwrapped.kind === ts.SyntaxKind.FalseKeyword) return false
  throw new Error(
    `Expected boolean literal for ${label} at ${formatLocation(projectRoot, mod, unwrapped)}`,
  )
}

function findDynamicImportSpecifiers(node: ts.Node): string[] {
  const found: string[] = []
  const visit = (current: ts.Node) => {
    if (
      ts.isCallExpression(current) &&
      current.expression.kind === ts.SyntaxKind.ImportKeyword &&
      current.arguments.length > 0
    ) {
      const arg = current.arguments[0]
      if (arg && ts.isStringLiteral(arg)) found.push(arg.text)
    }
    ts.forEachChild(current, visit)
  }
  visit(node)
  return found
}

/**
 * Extracts a zero-React `RouteManifest` directly from `web/app/routes/router.ts` and its domain
 * `*.routes.ts` modules via strict TypeScript AST analysis, keeping `*.routes.ts` as the single
 * source of truth and failing fast on unsupported syntax.
 */
export function extractRouteManifest(
  projectRoot: string,
  options: {
    enabledExtensionIds?: readonly DifyExtensionId[]
    extensionPackages?: Readonly<Record<DifyExtensionId, ExtensionPackageMeta>>
    onReadFile?: (filePath: string) => void
  } = {},
): RouteManifest {
  const repoRoot = path.resolve(projectRoot, '..')
  const extensionPackages = options.extensionPackages ?? discoverExtensionPackages(repoRoot)
  const enabledExtensionIds =
    options.enabledExtensionIds ??
    resolveEnabledExtensionIds(process.env.DIFY_EXTENSIONS, extensionPackages)
  const moduleCache = new Map<string, ParsedModule>()
  const getModule = (filePath: string) => {
    let mod = moduleCache.get(filePath)
    if (!mod) {
      options.onReadFile?.(filePath)
      mod = parseModule(filePath)
      moduleCache.set(filePath, mod)
    }
    return mod
  }

  const resolveBinding = (
    mod: ParsedModule,
    name: string,
    seen: ReadonlySet<string> = new Set(),
  ): { mod: ParsedModule; expr: ts.Expression } | undefined => {
    const visitKey = `${mod.filePath}#${name}`
    if (seen.has(visitKey)) {
      const rel = path.relative(projectRoot, mod.filePath).replaceAll('\\', '/')
      throw new Error(`Circular route binding "${name}" detected in ${rel}`)
    }
    const nextSeen = new Set(seen)
    nextSeen.add(visitKey)

    const local = mod.declarations.get(name)
    if (local) {
      const unwrapped = unwrapExpression(local)
      if (ts.isIdentifier(unwrapped)) {
        const chained = resolveBinding(mod, unwrapped.text, nextSeen)
        if (chained) return chained
      }
      return { mod, expr: local }
    }
    const imp = mod.imports.get(name)
    if (!imp || (!imp.specifier.startsWith('.') && !imp.specifier.startsWith('@/')))
      return undefined
    const targetPath = resolveModuleFile(projectRoot, mod.filePath, imp.specifier)
    const targetMod = getModule(targetPath)
    return resolveBinding(targetMod, imp.importedName, nextSeen)
  }

  const toWebRelative = (mod: ParsedModule, specifier: string) =>
    path
      .relative(projectRoot, resolveModuleFile(projectRoot, mod.filePath, specifier))
      .replaceAll('\\', '/')

  const collectObjectProperties = (
    mod: ParsedModule,
    obj: ts.ObjectLiteralExpression,
    context: 'route' | 'handle' | 'startup' | 'lazy',
  ): Map<string, { mod: ParsedModule; expr: ts.Expression }> => {
    const props = new Map<string, { mod: ParsedModule; expr: ts.Expression }>()
    for (const prop of obj.properties) {
      if (ts.isSpreadAssignment(prop)) {
        const spreadExpr = unwrapExpression(prop.expression)
        if (context === 'route') {
          if (
            ts.isCallExpression(spreadExpr) &&
            ts.isIdentifier(spreadExpr.expression) &&
            ALLOWED_ROUTE_SPREAD_CALLS.has(spreadExpr.expression.text)
          ) {
            continue
          }
          if (
            ts.isIdentifier(spreadExpr) &&
            ALLOWED_ROUTE_SPREAD_IDENTIFIERS.has(spreadExpr.text)
          ) {
            continue
          }
        }
        if (ts.isIdentifier(spreadExpr)) {
          const resolved = resolveBinding(mod, spreadExpr.text)
          if (resolved) {
            const resolvedExpr = unwrapExpression(resolved.expr)
            if (ts.isObjectLiteralExpression(resolvedExpr)) {
              for (const [k, v] of collectObjectProperties(resolved.mod, resolvedExpr, context))
                props.set(k, v)
              continue
            }
          }
        } else if (ts.isObjectLiteralExpression(spreadExpr)) {
          for (const [k, v] of collectObjectProperties(mod, spreadExpr, context)) props.set(k, v)
          continue
        }
        throw new Error(
          `Unsupported spread "...${spreadExpr.getText(mod.sourceFile)}" in ${context} object at ${formatLocation(projectRoot, mod, prop)}`,
        )
      }

      if (ts.isPropertyAssignment(prop)) {
        const key = getPropertyKey(prop)
        if (!key) {
          throw new Error(
            `Unsupported computed property in ${context} object at ${formatLocation(projectRoot, mod, prop)}`,
          )
        }
        props.set(key, { mod, expr: prop.initializer })
      } else if (ts.isShorthandPropertyAssignment(prop)) {
        props.set(prop.name.text, { mod, expr: prop.name })
      } else {
        throw new Error(
          `Unsupported property syntax in ${context} object at ${formatLocation(projectRoot, mod, prop)}`,
        )
      }
    }
    return props
  }

  const extractStartupPolicy = (mod: ParsedModule, expr: ts.Expression): StartupShellPolicy => {
    const unwrapped = unwrapExpression(expr)
    if (!ts.isObjectLiteralExpression(unwrapped)) {
      throw new Error(
        `Expected static object literal for handle.startup at ${formatLocation(projectRoot, mod, unwrapped)}`,
      )
    }

    const props = collectObjectProperties(mod, unwrapped, 'startup')
    for (const key of props.keys()) {
      if (!VALID_STARTUP_KEYS.has(key)) {
        throw new Error(
          `Unsupported handle.startup property "${key}" at ${formatLocation(projectRoot, mod, unwrapped)}`,
        )
      }
    }

    const policy: {
      shell?: StartupShellPolicy['shell']
      panel?: boolean
      requireSession?: boolean
      agentV2Only?: boolean
    } = {}

    const shellEntry = props.get('shell')
    if (shellEntry) {
      const shell = getStringLiteral(projectRoot, shellEntry.mod, shellEntry.expr, 'startup.shell')
      if (!VALID_STARTUP_SHELLS.has(shell)) {
        throw new Error(
          `Invalid startup.shell "${shell}" at ${formatLocation(projectRoot, shellEntry.mod, shellEntry.expr)}`,
        )
      }
      policy.shell = shell as StartupShellPolicy['shell']
    }

    const panelEntry = props.get('panel')
    if (panelEntry)
      policy.panel = getBooleanLiteral(
        projectRoot,
        panelEntry.mod,
        panelEntry.expr,
        'startup.panel',
      )

    const requireSessionEntry = props.get('requireSession')
    if (requireSessionEntry)
      policy.requireSession = getBooleanLiteral(
        projectRoot,
        requireSessionEntry.mod,
        requireSessionEntry.expr,
        'startup.requireSession',
      )

    const agentV2OnlyEntry = props.get('agentV2Only')
    if (agentV2OnlyEntry)
      policy.agentV2Only = getBooleanLiteral(
        projectRoot,
        agentV2OnlyEntry.mod,
        agentV2OnlyEntry.expr,
        'startup.agentV2Only',
      )

    return policy
  }

  const extractHandleMetadata = (
    mod: ParsedModule,
    expr: ts.Expression,
  ): { startup?: StartupShellPolicy; i18nPreload?: I18nPreloadKind } => {
    const unwrapped = unwrapExpression(expr)
    if (ts.isIdentifier(unwrapped)) {
      const resolved = resolveBinding(mod, unwrapped.text)
      if (!resolved) {
        throw new Error(
          `Could not resolve route handle "${unwrapped.text}" at ${formatLocation(projectRoot, mod, unwrapped)}`,
        )
      }
      return extractHandleMetadata(resolved.mod, resolved.expr)
    }
    if (!ts.isObjectLiteralExpression(unwrapped)) {
      throw new Error(
        `Expected static object literal for route handle at ${formatLocation(projectRoot, mod, unwrapped)}`,
      )
    }

    const props = collectObjectProperties(mod, unwrapped, 'handle')
    let startup: StartupShellPolicy | undefined
    let i18nPreload: I18nPreloadKind | undefined

    const startupEntry = props.get('startup')
    if (startupEntry) startup = extractStartupPolicy(startupEntry.mod, startupEntry.expr)

    const i18nPreloadEntry = props.get('i18nPreload')
    if (i18nPreloadEntry) {
      const kind = getStringLiteral(
        projectRoot,
        i18nPreloadEntry.mod,
        i18nPreloadEntry.expr,
        'handle.i18nPreload',
      )
      if (!VALID_I18N_PRELOADS.has(kind)) {
        throw new Error(
          `Invalid handle.i18nPreload "${kind}" at ${formatLocation(projectRoot, i18nPreloadEntry.mod, i18nPreloadEntry.expr)}`,
        )
      }
      i18nPreload = kind as I18nPreloadKind
    }

    return { startup, i18nPreload }
  }

  const collectDynamicImports = (
    sourceMod: ParsedModule,
    expr: ts.Expression,
    label: string,
  ): string[] => {
    const unwrapped = unwrapExpression(expr)
    if (ts.isIdentifier(unwrapped)) {
      const resolved = resolveBinding(sourceMod, unwrapped.text)
      if (!resolved) {
        throw new Error(
          `Could not resolve ${label} identifier "${unwrapped.text}" at ${formatLocation(projectRoot, sourceMod, unwrapped)}`,
        )
      }
      return collectDynamicImports(resolved.mod, resolved.expr, label)
    }
    const specifiers = findDynamicImportSpecifiers(unwrapped)
    if (specifiers.length === 0) {
      throw new Error(
        `Expected dynamic import() in ${label} at ${formatLocation(projectRoot, sourceMod, unwrapped)}`,
      )
    }
    return specifiers.map((specifier) => toWebRelative(sourceMod, specifier))
  }

  function extractRouteArray(mod: ParsedModule, expr: ts.Expression): RouteManifestNode[] {
    const unwrapped = unwrapExpression(expr)
    if (ts.isIdentifier(unwrapped)) {
      const resolved = resolveBinding(mod, unwrapped.text)
      if (!resolved) {
        throw new Error(
          `Could not resolve route array identifier "${unwrapped.text}" at ${formatLocation(projectRoot, mod, unwrapped)}`,
        )
      }
      return extractRouteArray(resolved.mod, resolved.expr)
    }
    if (ts.isArrayLiteralExpression(unwrapped)) {
      const result: RouteManifestNode[] = []
      for (const element of unwrapped.elements) {
        if (ts.isSpreadElement(element)) {
          result.push(...extractRouteArray(mod, element.expression))
        } else {
          result.push(extractRouteObject(mod, element))
        }
      }
      return result
    }
    if (
      ts.isCallExpression(unwrapped) &&
      ts.isIdentifier(unwrapped.expression) &&
      unwrapped.expression.text === 'getExtensionRoutes' &&
      unwrapped.arguments.length === 1
    ) {
      const mount = getStringLiteral(
        projectRoot,
        mod,
        unwrapped.arguments[0]!,
        'getExtensionRoutes mount',
      )
      const exportName = `${mount.replace(/\.([a-z])/g, (_, ch: string) => ch.toUpperCase())}Routes`
      const result: RouteManifestNode[] = []
      for (const extId of enabledExtensionIds) {
        const meta = extensionPackages[extId]
        if (!meta?.routesFile) continue
        const routesFilePath = meta.routesFile
        if (!fs.existsSync(routesFilePath)) continue
        const extMod = getModule(routesFilePath)
        const extDecl = extMod.declarations.get(exportName)
        if (extDecl) result.push(...extractRouteArray(extMod, extDecl))
      }
      return result
    }
    if (
      ts.isCallExpression(unwrapped) &&
      ts.isIdentifier(unwrapped.expression) &&
      ALLOWED_ROUTE_ARRAY_WRAPPERS.has(unwrapped.expression.text) &&
      unwrapped.arguments.length === 1
    ) {
      const arg = unwrapped.arguments[0]
      if (arg) return extractRouteArray(mod, arg)
    }
    throw new Error(
      `Unsupported route array expression "${unwrapped.getText(mod.sourceFile)}" at ${formatLocation(projectRoot, mod, unwrapped)}`,
    )
  }

  function extractRouteObject(mod: ParsedModule, expr: ts.Expression): RouteManifestNode {
    const unwrapped = unwrapExpression(expr)
    if (ts.isIdentifier(unwrapped)) {
      const resolved = resolveBinding(mod, unwrapped.text)
      if (!resolved) {
        throw new Error(
          `Could not resolve route object identifier "${unwrapped.text}" at ${formatLocation(projectRoot, mod, unwrapped)}`,
        )
      }
      return extractRouteObject(resolved.mod, resolved.expr)
    }
    if (!ts.isObjectLiteralExpression(unwrapped)) {
      throw new Error(
        `Expected route object literal at ${formatLocation(projectRoot, mod, unwrapped)}`,
      )
    }

    const props = collectObjectProperties(mod, unwrapped, 'route')
    const pathEntry = props.get('path')
    const routePath = pathEntry
      ? getStringLiteral(projectRoot, pathEntry.mod, pathEntry.expr, 'route.path')
      : undefined
    const indexEntry = props.get('index')
    const index = indexEntry
      ? getBooleanLiteral(projectRoot, indexEntry.mod, indexEntry.expr, 'route.index')
      : undefined

    const preloadModules: string[] = []
    let startup: StartupShellPolicy | undefined
    let i18nPreload: I18nPreloadKind | undefined

    const handleEntry = props.get('handle')
    if (handleEntry) {
      const parsed = extractHandleMetadata(handleEntry.mod, handleEntry.expr)
      startup = parsed.startup
      i18nPreload = parsed.i18nPreload
    }

    const lazyEntry = props.get('lazy')
    if (lazyEntry) {
      let lazyMod = lazyEntry.mod
      let lazyExpr = unwrapExpression(lazyEntry.expr)
      if (ts.isIdentifier(lazyExpr)) {
        const resolved = resolveBinding(lazyMod, lazyExpr.text)
        if (!resolved) {
          throw new Error(
            `Could not resolve route.lazy identifier "${lazyExpr.text}" at ${formatLocation(projectRoot, lazyMod, lazyExpr)}`,
          )
        }
        lazyMod = resolved.mod
        lazyExpr = unwrapExpression(resolved.expr)
      }
      if (!ts.isObjectLiteralExpression(lazyExpr)) {
        throw new Error(
          `Expected React Router v8 object literal for route.lazy (e.g. lazy: { Component, handle }) at ${formatLocation(projectRoot, lazyMod, lazyExpr)}`,
        )
      }
      const lazyProps = collectObjectProperties(lazyMod, lazyExpr, 'lazy')
      const componentEntry = lazyProps.get('Component')
      if (componentEntry) {
        preloadModules.push(
          ...collectDynamicImports(componentEntry.mod, componentEntry.expr, 'lazy.Component'),
        )
      }
      const lazyHandleEntry = lazyProps.get('handle')
      if (lazyHandleEntry) {
        if (handleEntry) {
          throw new Error(
            `Route defines both static handle and lazy.handle (React Router discards lazy.handle) at ${formatLocation(projectRoot, mod, unwrapped)}`,
          )
        }
        const lazyHandleExpr = unwrapExpression(lazyHandleEntry.expr)
        if (
          !ts.isCallExpression(lazyHandleExpr) ||
          !ts.isIdentifier(lazyHandleExpr.expression) ||
          lazyHandleExpr.expression.text !== 'lazyDetailSidebarHandle' ||
          lazyHandleExpr.arguments.length !== 2
        ) {
          throw new Error(
            `Unsupported lazy.handle expression (use lazyDetailSidebarHandle) at ${formatLocation(projectRoot, lazyHandleEntry.mod, lazyHandleExpr)}`,
          )
        }
        const [sidebarLoaderArg, metaArg] = lazyHandleExpr.arguments
        preloadModules.push(
          ...collectDynamicImports(lazyHandleEntry.mod, sidebarLoaderArg!, 'lazy.handle sidebar'),
        )
        const parsed = extractHandleMetadata(lazyHandleEntry.mod, metaArg!)
        startup = parsed.startup
        i18nPreload = parsed.i18nPreload
      }
    }

    const childrenEntry = props.get('children')
    const children = childrenEntry
      ? extractRouteArray(childrenEntry.mod, childrenEntry.expr)
      : undefined

    const uniquePreloads = Array.from(new Set(preloadModules))
    const node: {
      path?: string
      index?: boolean
      preloadModules?: readonly string[]
      i18nPreload?: I18nPreloadKind
      startup?: StartupShellPolicy
      children?: readonly RouteManifestNode[]
    } = {}
    if (routePath !== undefined) node.path = routePath
    if (index) node.index = true
    if (uniquePreloads.length > 0) node.preloadModules = uniquePreloads
    if (i18nPreload !== undefined) node.i18nPreload = i18nPreload
    if (startup !== undefined) node.startup = startup
    if (children !== undefined) node.children = children
    return node
  }

  const routerFile = path.join(projectRoot, 'app/routes/router.ts')
  const routerMod = getModule(routerFile)
  const rootChildrenExpr = routerMod.declarations.get('rootChildren')
  if (!rootChildrenExpr) {
    throw new Error(`Expected top-level "rootChildren" declaration in ${routerFile}`)
  }

  return {
    routes: extractRouteArray(routerMod, rootChildrenExpr),
  }
}

export function routeManifestPlugin(
  projectRoot: string,
  options: {
    enabledExtensionIds?: readonly DifyExtensionId[]
    extensionPackages?: Readonly<Record<DifyExtensionId, ExtensionPackageMeta>>
  } = {},
): Plugin {
  const routesDirPrefix = `${normalizePath(path.join(projectRoot, 'app/routes'))}/`
  const routerFile = normalizePath(path.join(projectRoot, 'app/routes/router.ts'))

  return {
    name: 'dify-route-manifest',
    resolveId(id) {
      if (id === VIRTUAL_ID) return RESOLVED_ID
    },
    load(id) {
      if (id !== RESOLVED_ID) return
      const manifest = extractRouteManifest(projectRoot, {
        enabledExtensionIds: options.enabledExtensionIds,
        extensionPackages: options.extensionPackages,
        onReadFile: (filePath) => this.addWatchFile(filePath),
      })
      return `export const routeManifest = ${JSON.stringify(manifest)};\n`
    },
    configureServer(server) {
      const onFileChange = (file: string) => {
        const normalized = normalizePath(file)
        if (
          normalized === routerFile ||
          (normalized.startsWith(routesDirPrefix) && normalized.endsWith('.routes.ts'))
        ) {
          const mod = server.moduleGraph.getModuleById(RESOLVED_ID)
          if (mod) server.moduleGraph.invalidateModule(mod)
        }
      }
      server.watcher.on('change', onFileChange)
      server.watcher.on('add', onFileChange)
      server.watcher.on('unlink', onFileChange)
    },
  }
}
