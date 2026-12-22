import type { Plugin } from 'vite'
import type { ContractModule } from './load.ts'
import { join, sep } from 'node:path'
import {
  contractsRoot,
  contractSource,
  parseContractSpecifier,
  resetSurfaces,
  siblingModule,
  surfaceInputs,
} from './load.ts'

// Virtual files live inside the package, so their `zod` and `@orpc/contract` imports resolve there.
const virtualRoot = join(contractsRoot, 'virtual') + sep

const moduleId = ({ surface, module }: ContractModule) => `${virtualRoot}${surface}/${module}.ts`

function parseId(id: string): ContractModule | undefined {
  if (!id.startsWith(virtualRoot)) return undefined
  const [surface, ...module] = id
    .slice(virtualRoot.length)
    .replace(/\.ts(?:\?.*)?$/, '')
    .split('/')
  return { surface: surface as ContractModule['surface'], module: module.join('/') }
}

/** Serves the `@dify/contracts` API modules, which are rendered from schemas and never written. */
export function contracts(): Plugin {
  const watched = new Set<string>()
  let root = ''
  let watch: ((files: string[]) => void) | undefined
  return {
    name: 'dify-contracts',
    enforce: 'pre',
    configResolved(config) {
      root = config.root
    },
    configureServer(server) {
      watch = (files) => {
        const added = files.filter((file) => !watched.has(file))
        for (const file of added) watched.add(file)
        if (added.length) server.watcher.add(added)
      }
    },
    resolveId(specifier, importer) {
      const requested = parseContractSpecifier(specifier)
      if (requested) return moduleId(requested)
      // A module runner asks for the URL of a module, which is relative to the root or `/@fs/`.
      const file = specifier.startsWith('/@fs/') ? specifier.slice('/@fs'.length) : specifier
      const id = [file, join(root, file)].find((path) => parseId(path))
      if (id) return id
      const parent = importer && specifier.startsWith('./') ? parseId(importer) : undefined
      return parent && moduleId(siblingModule(parent, specifier))
    },
    load(id) {
      const requested = parseId(id)
      if (!requested) return undefined
      const code = contractSource(requested)
      watch?.(surfaceInputs(requested.surface))
      return { code, map: { mappings: '' }, moduleSideEffects: false }
    },
    hotUpdate({ file, modules }) {
      if (!watched.has(file)) return undefined
      resetSurfaces()
      const { moduleGraph } = this.environment
      const affected = [...moduleGraph.idToModuleMap.values()].filter(
        ({ id }) => id !== null && parseId(id),
      )
      for (const module of affected) moduleGraph.invalidateModule(module)
      return [...modules, ...affected]
    },
  }
}
