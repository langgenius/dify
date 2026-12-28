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
 * Generates build-time virtual modules for the extensions enabled by `DIFY_EXTENSIONS`:
 * - `virtual:dify-extensions`: UI/slot/section extensions + unrolled static composite hooks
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
        if (routeIds.length === 0) {
          return 'export const extensionRoutesByMount = {}\n'
        }
        const imports = routeIds.map((extId, index) => {
          const entry = normalizePath(extensionPackages[extId]!.routesFile!)
          return `import * as routes_${index} from '${entry}'`
        })
        const standaloneExpr = routeIds
          .map((_, index) => `...(routes_${index}.standaloneRoutes ?? [])`)
          .join(', ')
        const consoleExpr = routeIds
          .map((_, index) => `...(routes_${index}.consoleRoutes ?? [])`)
          .join(', ')
        const consoleDatasetsExpr = routeIds
          .map((_, index) => `...(routes_${index}.consoleDatasetsRoutes ?? [])`)
          .join(', ')
        return [
          ...imports,
          'export const extensionRoutesByMount = {',
          `  standalone: [${standaloneExpr}],`,
          `  console: [${consoleExpr}],`,
          `  'console.datasets': [${consoleDatasetsExpr}],`,
          '}',
          '',
        ].join('\n')
      }

      if (id === EXTENSIONS_RESOLVED_ID) {
        if (enabledExtensionIds.length === 0) {
          return [
            'const NOOP_OFFER_ELIGIBILITY = { eligible: false, isError: false, refetch: () => {} }',
            'export const activeExtensions = []',
            'export function useIntegrationSectionEnabledMap() { return {} }',
            'export function useIntegrationSectionNavEntries() { return [] }',
            'export function useDatasetSettingsSectionControllers() { return [] }',
            'export function useBillingPricingOfferEligibility() { return NOOP_OFFER_ELIGIBILITY }',
            'export function useBillingPlanCardOffer() { return null }',
            'export function useUploadScanFeedback() { return null }',
            'export function useAccountSettingTabEntries() { return [] }',
            '',
          ].join('\n')
        }
        const imports = enabledExtensionIds.map((extId, index) => {
          const pkg = extensionPackages[extId]!
          const entry = normalizePath(pkg.entryFile)
          return `import { extension as ext_${index} } from '${entry}'`
        })
        const names = enabledExtensionIds.map((_, index) => `ext_${index}`)
        const enabledCalls = names.map(
          (name, index) =>
            `  const enabled_${index} = ${name}.integrationSections?.[0]?.useEnabled()`,
        )
        const enabledEntries = names.map(
          (name, index) =>
            `  if (${name}.integrationSections?.[0]) result[${name}.integrationSections[0].id] = Boolean(enabled_${index})`,
        )
        const navCalls = names.map(
          (name, index) =>
            `  const nav_${index} = ${name}.integrationSections?.[0]?.useNavEntry() ?? null`,
        )
        const navEntries = names.map(
          (name, index) =>
            `  if (${name}.integrationSections?.[0] && nav_${index}) result.push({ id: ${name}.integrationSections[0].id, entry: nav_${index} })`,
        )
        const datasetCalls = names.map(
          (name, index) =>
            `  const ds_${index} = ${name}.datasetSettingsSections?.[0]?.useController(params) ?? null`,
        )
        const datasetEntries = names.map(
          (name, index) =>
            `  if (${name}.datasetSettingsSections?.[0] && ds_${index}) result.push({ ext: ${name}.datasetSettingsSections[0], controller: ds_${index} })`,
        )
        const offerEligibilityCalls = names.map(
          (name, index) =>
            `  const elig_${index} = ${name}.billingPricingOffer?.useEligibility(params) ?? null`,
        )
        const offerEligibilityResult = names
          .map((_, index) => `elig_${index}`)
          .concat('NOOP_OFFER_ELIGIBILITY')
          .join(' ?? ')
        const planCardOfferCalls = names.map(
          (name, index) =>
            `  const offer_${index} = ${name}.billingPricingOffer?.usePlanCardOffer(params) ?? null`,
        )
        const planCardOfferResult = names
          .map((_, index) => `offer_${index}`)
          .concat('null')
          .join(' ?? ')
        const uploadScanCalls = names.map(
          (name, index) =>
            `  const scan_${index} = ${name}.uploadScanFeedback?.useFeedback() ?? null`,
        )
        const uploadScanResult = names
          .map((_, index) => `scan_${index}`)
          .concat('null')
          .join(' ?? ')
        const settingsTabCalls = names.map(
          (name, index) =>
            `  const tab_${index} = ${name}.accountSettingTabs?.[0]?.useEntry() ?? null`,
        )
        const settingsTabEntries = names.map(
          (name, index) =>
            `  if (${name}.accountSettingTabs?.[0] && tab_${index}) result.push({ ext: ${name}.accountSettingTabs[0], entry: tab_${index} })`,
        )
        return [
          ...imports,
          'const NOOP_OFFER_ELIGIBILITY = { eligible: false, isError: false, refetch: () => {} }',
          `export const activeExtensions = [${names.join(', ')}]`,
          'export function useIntegrationSectionEnabledMap() {',
          ...enabledCalls,
          '  const result = {}',
          ...enabledEntries,
          '  return result',
          '}',
          'export function useIntegrationSectionNavEntries() {',
          ...navCalls,
          '  const result = []',
          ...navEntries,
          '  return result',
          '}',
          'export function useDatasetSettingsSectionControllers(params) {',
          ...datasetCalls,
          '  const result = []',
          ...datasetEntries,
          '  return result',
          '}',
          'export function useBillingPricingOfferEligibility(params) {',
          ...offerEligibilityCalls,
          `  return ${offerEligibilityResult}`,
          '}',
          'export function useBillingPlanCardOffer(params) {',
          ...planCardOfferCalls,
          `  return ${planCardOfferResult}`,
          '}',
          'export function useUploadScanFeedback() {',
          ...uploadScanCalls,
          `  return ${uploadScanResult}`,
          '}',
          'export function useAccountSettingTabEntries() {',
          ...settingsTabCalls,
          '  const result = []',
          ...settingsTabEntries,
          '  return result',
          '}',
          '',
        ].join('\n')
      }

      if (id === POLICIES_RESOLVED_ID) {
        const policyIds = enabledExtensionIds.filter(
          (extId) => extensionPackages[extId]?.policiesFile,
        )
        if (policyIds.length === 0) {
          return 'export const activeExtensionPolicies = []\n'
        }
        const imports = policyIds.map((extId, index) => {
          const entry = normalizePath(extensionPackages[extId]!.policiesFile!)
          return `import { createExtensionPolicies as policy_${index} } from '${entry}'`
        })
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
