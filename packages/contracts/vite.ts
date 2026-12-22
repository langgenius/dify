import type { Plugin, ViteDevServer } from 'vite'
import { join } from 'node:path'
import {
  contractSource,
  parseContractFile,
  resetSurfaces,
  resolveContract,
  surfaceInputs,
} from './load.ts'

/** Serves the `@dify/contracts` API modules, which are rendered from schemas and never written. */
export function contracts(): Plugin {
  const watched = new Set<string>()
  const watchedSurfaces = new Set<string>()
  let root = ''
  let server: ViteDevServer | undefined
  return {
    name: 'dify-contracts',
    enforce: 'pre',
    configResolved(config) {
      root = config.root
    },
    configureServer(value) {
      server = value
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
      const code = contractSource(requested)
      if (server && !watchedSurfaces.has(requested.surface)) {
        watchedSurfaces.add(requested.surface)
        const added = surfaceInputs(requested.surface).filter((file) => !watched.has(file))
        for (const file of added) watched.add(file)
        server.watcher.add(added)
      }
      return { code, map: { mappings: '' }, moduleSideEffects: false }
    },
    hotUpdate({ file, modules }) {
      if (!watched.has(file)) return undefined
      resetSurfaces()
      // Look for new inputs when the surfaces load again.
      watchedSurfaces.clear()
      const { moduleGraph } = this.environment
      const affected = [...moduleGraph.idToModuleMap.values()].filter(
        ({ id }) => id !== null && parseContractFile(id),
      )
      for (const module of affected) moduleGraph.invalidateModule(module)
      return [...modules, ...affected]
    },
  }
}
