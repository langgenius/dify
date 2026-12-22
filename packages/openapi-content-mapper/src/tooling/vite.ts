import type { Plugin, Rolldown, ViteDevServer } from 'vite'
import { createHash } from 'node:crypto'
import { existsSync, statSync } from 'node:fs'
import { readFile, realpath } from 'node:fs/promises'
import { dirname, relative, resolve, sep } from 'node:path'
import { setTimeout } from 'node:timers/promises'
import { loadOperationConfigs } from './operation-config.js'
import { errorsQuery, moduleQuery, queryQuery } from './router.js'
import { isSource, refreshDocument } from './source.js'
import { compileRuntime } from './transform.js'

export function openapi(
  options: {
    include?: RegExp
    /** Absolute path or import specifier of a module exporting a default RuntimeConfig. */
    runtime?: (fileName: string) => string | undefined
    /** Serve each document as one module in development and tests. Builds always split it. */
    singleModuleInDev?: boolean
  } = {},
): Plugin {
  const include = options.include ?? /\.(openapi-source|openapi|ya?ml)$/
  const cache = new Map<string, ReturnType<typeof compileRuntime>>()
  const realPaths = new Map<string, string>()
  let root = process.cwd()
  let server: ViteDevServer | undefined
  let groupErrors = false
  let single = false
  const dependencies = new Map<string, ReturnType<typeof compileRuntime>['dependencies']>()
  const watchedDirectories = new Set<string>()
  function isWatched(path: string) {
    return [...watchedDirectories].some(
      (watched) => path === watched || path.startsWith(`${watched}${sep}`),
    )
  }
  function watchDirectory(directory: string) {
    if (!server || isWatched(directory)) return
    watchedDirectories.add(directory)
    server.watcher.add(directory)
  }
  const outdated = new Set<string>()
  let refreshing = false

  /**
   * An exporter can take seconds, so run it in the background. Pages keep the previous document until
   * a different one is ready, and also when the export fails.
   */
  async function refreshLater(fileName: string) {
    outdated.add(fileName)
    if (refreshing || !server) return
    refreshing = true
    const { config, environments } = server
    while (outdated.size) {
      // Collect the other files of a branch switch or a formatter run.
      await setTimeout(100)
      const files = [...outdated]
      outdated.clear()
      for (const file of files) {
        try {
          if (!(await refreshDocument(await readFile(file, 'utf8'), file))) continue
          cache.delete(file)
          for (const environment of Object.values(environments)) {
            const { moduleGraph } = environment
            for (const module of moduleGraph.getModulesByFile(file) ?? [])
              moduleGraph.invalidateModule(module)
            // Other modules of the document are only reachable through this one.
            const entry = moduleGraph.getModuleById(file)
            if (entry) await environment.reloadModule(entry)
          }
        } catch (error) {
          config.logger.error(`Kept the previous API document: ${String(error)}`)
        }
      }
    }
    refreshing = false
  }
  async function compile(fileName: string, context: Pick<Rolldown.PluginContext, 'resolve'>) {
    return compileRuntime(
      await readFile(fileName, 'utf8'),
      fileName,
      options.runtime?.(fileName),
      await loadOperationConfigs(fileName, async (specifier, importer) => {
        const resolved = await context.resolve(specifier, importer, { skipSelf: true })
        if (!resolved || resolved.external)
          throw new Error(`Cannot inspect sidecar re-export ${specifier} from ${importer}`)
        return resolved.id
      }),
      // Once loaded, a command source changes only through `refreshLater`.
      server !== undefined && dependencies.has(fileName),
    )
  }
  return {
    name: 'openapi-content-mapper',
    enforce: 'pre',
    // Vite scans and optimizes dependencies with its own loader. Give it the complete runtime of a
    // document, so the scan finds the dependencies of sidecars and transports, and a document from
    // an npm package still works after optimization.
    config: () => ({
      optimizeDeps: {
        extensions: ['.openapi-source', '.openapi', '.yaml', '.yml'],
        rolldownOptions: {
          plugins: [
            {
              name: 'openapi-content-mapper-dependencies',
              async load(id) {
                include.lastIndex = 0
                if (id.includes('?') || !include.test(id)) return
                const render = await compile(id, this)
                return { code: render.singleModule(), moduleType: 'js' }
              },
            },
          ],
        },
      },
    }),
    configureServer(value) {
      server = value
      // Vite already watches its root recursively. Re-adding directories starts
      // another initial scan, which can swallow new files with ignoreInitial.
      watchedDirectories.clear()
      watchedDirectories.add(resolve(value.config.root))
    },
    configResolved(config) {
      root = config.root
      single = options.singleModuleInDev === true && config.command === 'serve'
    },
    async resolveId(source, importer) {
      const marker = moduleQuery(source)
      const offset = source.indexOf(marker)
      const suffix = offset < 0 ? '' : source.slice(offset)
      const bare = offset < 0 ? source : source.slice(0, offset)
      include.lastIndex = 0
      if (bare.includes('?') || !include.test(bare)) return
      if (bare.startsWith('/@fs/')) return bare.slice(4) + suffix
      // Keep the logical extension when .openapi is a symlink to a .json file.
      // Otherwise Vite realpaths it and its built-in JSON plugin takes over.
      if (bare.endsWith('.openapi')) {
        const candidate =
          bare.startsWith('.') && importer
            ? resolve(dirname(importer.split('?')[0]!), bare)
            : bare.startsWith('/')
              ? existsSync(bare)
                ? bare
                : resolve(root, `.${bare}`)
              : undefined
        if (candidate && existsSync(candidate)) return candidate + suffix
      }
      if (suffix) {
        // Browser URLs are root-relative, while build imports use filesystem paths.
        const resolved = await this.resolve(bare, importer, { skipSelf: true })
        if (resolved) return resolved.id + suffix
      }
    },
    async load(id) {
      const marker = moduleQuery(id)
      const isQuery = marker === errorsQuery ? 'errors' : marker === queryQuery
      const [fileName, encoded] = id.split(marker)
      if (!fileName) return
      // Leave ?raw / ?url imports to Vite.
      include.lastIndex = 0
      if (fileName.includes('?') || !include.test(fileName)) return
      this.addWatchFile(fileName)
      let render = cache.get(fileName)
      if (!render) {
        render = await compile(fileName, this)
        cache.set(fileName, render)
        const physical = await realpath(fileName)
        realPaths.set(fileName, physical)
        this.addWatchFile(physical)
      }
      dependencies.set(fileName, render.dependencies)
      // One-off builds never re-read inputs; registering them for every module is quadratic.
      const { source, sidecars } = render.dependencies
      for (const dependency of server || this.meta.watchMode ? [...source, ...sidecars] : []) {
        const stat = statSync(dependency, { throwIfNoEntry: false })
        // Vite treats addWatchFile as an implicit import. Missing optional
        // inputs and directories belong to the watcher, not its module graph.
        if (server && (!stat || stat.isDirectory()))
          watchDirectory(stat?.isDirectory() ? dependency : dirname(dependency))
        // Registering a file that was just created makes Chokidar treat it as known, so its
        // watched directory never reports the addition and other modules stay stale.
        else if (!server) this.addWatchFile(dependency)
        else if (!isWatched(dependency)) server.watcher.add(dependency)
      }
      watchDirectory(dirname(fileName))
      return {
        code:
          single && encoded === undefined
            ? render.singleModule()
            : render(
                encoded === undefined ? undefined : JSON.parse(decodeURIComponent(encoded)),
                isQuery,
              ),
        // Generated namespaces have no source positions in the specification.
        // Stop downstream transforms from embedding the full document in every module's map.
        map: { mappings: '' },
        // Namespaces only construct operations. Without this, a runtime sidecar with side effects
        // ties every page to all namespaces and moves all used operations into one shared chunk.
        moduleSideEffects: false,
      }
    },
    options(input) {
      // Rolldown requires extensible entry exports to group entries without moving dependencies.
      groupErrors =
        input.preserveEntrySignatures === false ||
        input.preserveEntrySignatures === 'allow-extension'
    },
    outputOptions(output) {
      // Keep static per-operation re-exports for tree-shaking, but coalesce their
      // retained dynamic entries. Do not pull shared dependencies out of other chunks.
      if (
        !groupErrors ||
        output.codeSplitting === false ||
        Object.entries(output).some(
          ([key, value]) => (key === 'manualChunks' || key === 'advancedChunks') && Boolean(value),
        )
      )
        return output
      const splitting = typeof output.codeSplitting === 'object' ? output.codeSplitting : {}
      return {
        ...output,
        codeSplitting: {
          ...splitting,
          groups: [
            ...(splitting.groups ?? []),
            {
              debugName: 'openapi-errors',
              name: (id: string) =>
                `openapi-errors-${createHash('sha256')
                  .update(relative(root, id.split(errorsQuery)[0]!).replaceAll('\\', '/'))
                  .digest('hex')
                  .slice(0, 12)}`,
              test: (id: string) => id.includes(errorsQuery),
              includeDependenciesRecursively: false,
            },
          ],
        },
      }
    },
    watchChange() {
      // A development server drops only what `hotUpdate` finds affected.
      if (!server) cache.clear()
    },
    hotUpdate(context) {
      const uses = (inputs: string[] = []) =>
        inputs.some((input) => context.file === input || context.file.startsWith(`${input}${sep}`))
      const modules = new Set(context.modules)
      for (const [file, physical] of realPaths) {
        const inputs = dependencies.get(file)
        const own = file === context.file || physical === context.file
        const exported = isSource(file)
        if (exported && (own || uses(inputs?.source))) void refreshLater(file)
        // A sidecar can be in a directory of exporter inputs, but it changes the modules by itself.
        const sidecar =
          [`${file}.queries.ts`, `${file}.errors.ts`].includes(context.file) ||
          uses(inputs?.sidecars)
        if (!sidecar && (exported || !own)) continue
        cache.delete(file)
        for (const module of this.environment.moduleGraph.getModulesByFile(file) ?? []) {
          this.environment.moduleGraph.invalidateModule(module)
          modules.add(module)
        }
      }
      return [...modules]
    },
  }
}
