import type { Plugin } from 'vite'
import type { DifyExtensionId, ExtensionPackageMeta } from '../../extensions/catalog.ts'
import path from 'node:path'
import { normalizePath } from 'vite'
import { discoverExtensionPackages } from '../../extensions/catalog.ts'

const EXTENSIONS_VIRTUAL_ID = 'virtual:dify-extensions'
const EXTENSIONS_RESOLVED_ID = `\0${EXTENSIONS_VIRTUAL_ID}`
const ROUTES_VIRTUAL_ID = 'virtual:dify-extension-routes'
const ROUTES_RESOLVED_ID = `\0${ROUTES_VIRTUAL_ID}`
const POLICIES_VIRTUAL_ID = 'virtual:dify-extension-policies'
const POLICIES_RESOLVED_ID = `\0${POLICIES_VIRTUAL_ID}`
const QUERY_GROUPS_VIRTUAL_ID = 'virtual:dify-extension-query-groups'
const QUERY_GROUPS_RESOLVED_ID = `\0${QUERY_GROUPS_VIRTUAL_ID}`

/**
 * Generates minimal static-import virtual modules for the extensions enabled by `DIFY_EXTENSIONS`:
 * - `virtual:dify-extensions`: `activeExtensions` array only (all hooks live in `web/extensions/registry.ts`)
 * - `virtual:dify-extension-routes`: lazy route definitions only (loaded by `router.ts` without
 *   pulling extension UI into the initial `index.html` entry chunk)
 * - `virtual:dify-extension-policies`: UI-free console query policies
 */
export function extensionsPlugin(
  repoRoot: string,
  enabledExtensionIds: readonly DifyExtensionId[],
  extensionPackages: Readonly<
    Record<DifyExtensionId, ExtensionPackageMeta>
  > = discoverExtensionPackages(repoRoot),
): Plugin {
  return {
    name: 'dify-extensions',
    enforce: 'pre',
    transform(code, id) {
      const cleanId = id.split('?')[0] ?? id
      if (!cleanId.endsWith('/app/styles/globals.css') || enabledExtensionIds.length === 0) return
      const stylesDir = path.dirname(cleanId)
      const extraSources = enabledExtensionIds.flatMap((extId) => {
        const pkg = extensionPackages[extId]
        if (!pkg) return []
        const srcDir = normalizePath(path.relative(stylesDir, path.join(pkg.packageRoot, 'src')))
        return [`@source '${srcDir}';`, `@source not '${srcDir}/**/*.{spec,test}.{ts,tsx}';`]
      })
      return `${code}\n${extraSources.join('\n')}\n`
    },
    resolveId(id) {
      if (id === EXTENSIONS_VIRTUAL_ID) return EXTENSIONS_RESOLVED_ID
      if (id === ROUTES_VIRTUAL_ID) return ROUTES_RESOLVED_ID
      if (id === POLICIES_VIRTUAL_ID) return POLICIES_RESOLVED_ID
      if (id === QUERY_GROUPS_VIRTUAL_ID) return QUERY_GROUPS_RESOLVED_ID
    },
    load(id) {
      if (id === ROUTES_RESOLVED_ID) {
        const routeIds = enabledExtensionIds.filter((extId) => extensionPackages[extId]?.routesFile)
        if (routeIds.length === 0) return 'export const extensionRoutesByMount = {}\n'
        const imports = routeIds.map(
          (extId, index) =>
            `import * as routes_${index} from '${normalizePath(extensionPackages[extId]!.routesFile!)}'`,
        )
        const joinMount = (exportName: string) =>
          routeIds.map((_, index) => `...(routes_${index}.${exportName} ?? [])`).join(', ')
        return [
          ...imports,
          'export const extensionRoutesByMount = {',
          `  standalone: [${joinMount('standaloneRoutes')}],`,
          `  console: [${joinMount('consoleRoutes')}],`,
          `  'console.datasets': [${joinMount('consoleDatasetsRoutes')}],`,
          '}',
          '',
        ].join('\n')
      }

      if (id === EXTENSIONS_RESOLVED_ID) {
        if (enabledExtensionIds.length === 0) return 'export const activeExtensions = []\n'
        const imports = enabledExtensionIds.map(
          (extId, index) =>
            `import { extension as ext_${index} } from '${normalizePath(extensionPackages[extId]!.entryFile)}'`,
        )
        const names = enabledExtensionIds.map((_, index) => `ext_${index}`)
        return `${imports.join('\n')}\nexport const activeExtensions = [${names.join(', ')}]\n`
      }

      if (id === POLICIES_RESOLVED_ID) {
        const policyIds = enabledExtensionIds.filter(
          (extId) => extensionPackages[extId]?.policiesFile,
        )
        if (policyIds.length === 0) return 'export const activeExtensionPolicies = []\n'
        const imports = policyIds.map(
          (extId, index) =>
            `import { createExtensionPolicies as policy_${index} } from '${normalizePath(extensionPackages[extId]!.policiesFile!)}'`,
        )
        const names = policyIds.map((_, index) => `policy_${index}`)
        return `${imports.join('\n')}\nexport const activeExtensionPolicies = [${names.join(', ')}]\n`
      }
      if (id === QUERY_GROUPS_RESOLVED_ID) {
        const groupIds = enabledExtensionIds.filter(
          (extId) => extensionPackages[extId]?.queryGroupsFile,
        )
        if (groupIds.length === 0) {
          return 'export const activeExtensionQueryGroups = []\n'
        }
        const imports = groupIds.map((extId, index) => {
          const entry = normalizePath(extensionPackages[extId]!.queryGroupsFile!)
          return `import { extensionQueryGroups as groups_${index} } from '${entry}'`
        })
        const spreads = groupIds.map((_, index) => `...groups_${index}`)
        return `${imports.join('\n')}\nexport const activeExtensionQueryGroups = [${spreads.join(', ')}]\n`
      }
    },
  }
}
