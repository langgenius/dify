import type { Plugin, ViteDevServer } from 'vite'
import type { Surface } from './render.ts'
import { join, sep } from 'node:path'
import { setTimeout } from 'node:timers/promises'
import {
  contractSource,
  inputDirectories,
  isOutdated,
  parseContractFile,
  refreshSurface,
  resolveContract,
  surfaceInputs,
} from './load.ts'

/** Serves the `@dify/contracts` API modules, which are rendered from schemas and never written. */
export function contracts(): Plugin {
  const surfaces = new Set<Surface>()
  const watched = new Set<string>()
  const directories = new Set<string>()
  let root = ''
  let server: ViteDevServer | undefined
  let allowOutdated = false
  let changed = false
  let refreshing = false

  function watchInputs(surface: Surface) {
    const addedDirectories = inputDirectories(surface).filter((path) => !directories.has(path))
    for (const directory of addedDirectories) directories.add(directory)
    const added = surfaceInputs(surface).filter((file) => !watched.has(file))
    for (const file of added) watched.add(file)
    server?.watcher.add([...addedDirectories, ...added.filter((file) => !isInDirectory(file))])
  }

  const isInDirectory = (file: string) =>
    [...directories].some((directory) => file.startsWith(`${directory}${sep}`))

  /** A new Python file counts as well: creating a missing one can fix a failed export. */
  const isInput = (file: string) =>
    watched.has(file) || (file.endsWith('.py') && isInDirectory(file))

  async function refresh({ config, environments }: ViteDevServer) {
    for (const surface of surfaces) {
      try {
        const modules = new Set(await refreshSurface(surface))
        watchInputs(surface)
        for (const environment of Object.values(environments))
          for (const module of environment.moduleGraph.idToModuleMap.values()) {
            const contract = module.id === null ? undefined : parseContractFile(module.id)
            if (contract?.surface === surface && modules.has(contract.module))
              await environment.reloadModule(module)
          }
      } catch (error) {
        config.logger.error(`Kept the previous ${surface} contracts: ${String(error)}`)
      }
    }
  }

  // Exporting the backend takes seconds, so pages keep the previous contracts meanwhile.
  async function refreshLater() {
    if (!server) return
    changed = true
    if (refreshing) return
    refreshing = true
    while (changed) {
      // Collect the other files of a branch switch or a formatter run.
      await setTimeout(100)
      changed = false
      await refresh(server)
    }
    refreshing = false
  }

  return {
    name: 'dify-contracts',
    enforce: 'pre',
    // Vite's dependency scan resolves with its plugins but loads files itself. Without these modules
    // the whole scan fails, and each dependency found later reloads the page or the browser tests.
    config: () => ({
      optimizeDeps: {
        rolldownOptions: {
          plugins: [
            {
              name: 'dify-contracts-scan',
              resolveId: resolveContract,
              load(id) {
                const requested = parseContractFile(id)
                return (
                  requested && { code: contractSource(requested, allowOutdated), moduleType: 'ts' }
                )
              },
            },
          ],
        },
      },
    }),
    configResolved(config) {
      root = config.root
    },
    configureServer(value) {
      server = value
      // Pages reload with the current contracts, but a test run must start with them.
      allowOutdated = server.config.mode !== 'test'
      server.watcher.on('all', (_event, file) => {
        if (isInput(file)) void refreshLater()
      })
    },
    resolveId(specifier, importer) {
      const contract = resolveContract(specifier, importer)
      if (contract) return contract
      // A module runner asks for the URL of a module, which is relative to the root or `/@fs/`.
      const file = specifier.startsWith('/@fs/') ? specifier.slice('/@fs'.length) : specifier
      return [file, join(root, file)].find((path) => parseContractFile(path))
    },
    load(id) {
      const requested = parseContractFile(id)
      if (!requested) return undefined
      const code = contractSource(requested, allowOutdated)
      if (server && !surfaces.has(requested.surface)) {
        surfaces.add(requested.surface)
        watchInputs(requested.surface)
        if (isOutdated(requested.surface)) void refreshLater()
      }
      return { code, map: { mappings: '' }, moduleSideEffects: false }
    },
  }
}
