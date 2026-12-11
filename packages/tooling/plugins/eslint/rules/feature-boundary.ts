import type { Rule } from 'eslint'
import {
  createImportSourceVisitor,
  resolveWebSpecifier,
  toWebRelativePath,
} from './import-path-utils.ts'

/**
 * Tier-1 shared platform features under `web/features/`. Every other feature folder is a
 * Tier-2 product feature. Platform features and `app/components/base` may depend on each
 * other, but never on a product feature.
 */
const SHARED_PLATFORM_FEATURES = new Set([
  'system-features',
  'account-profile',
  'theme',
  'app-access-error',
  'knowledge-fs-availability',
  'marketplace',
  'dsl-import',
  'file-scan',
  'logs',
  'log-export',
  'tag-management',
])

/**
 * Deep feature paths that are intentionally public. `features/logs` currently only contains
 * the shared `filters/` folder; remove this entry once that folder is flattened into
 * root-level `features/logs/<file>` entrypoints.
 */
const ALLOWED_DEEP_FEATURE_PREFIXES = ['logs/filters/']

const EXTENSION_PATTERN = /\.[cm]?[jt]sx?$/u

type FeatureTarget = {
  feature: string
  /** Path segments below `features/<feature>/`, with extension and trailing `index` removed. */
  innerSegments: string[]
}

function parseFeatureTarget(target: string): FeatureTarget | undefined {
  const segments = target.replace(EXTENSION_PATTERN, '').split('/')
  if (segments[0] !== 'features' || !segments[1]) return undefined
  const innerSegments = segments.slice(2)
  if (innerSegments.at(-1) === 'index') innerSegments.pop()
  return { feature: segments[1], innerSegments }
}

function getCurrentFeature(currentFile: string) {
  const segments = currentFile.split('/')
  return segments[0] === 'features' && segments.length >= 3 ? segments[1] : undefined
}

/** Next.js App Router files outside `app/components/` own route mounting and may wire feature internals. */
function isAppRouteFile(currentFile: string) {
  return currentFile.startsWith('app/') && !currentFile.startsWith('app/components/')
}

function isBaseComponentFile(currentFile: string) {
  return currentFile.startsWith('app/components/base/')
}

/** Returns the non-base `app/components/<domain>` that `target` points into, if any. */
function getNonBaseComponentDomain(target: string) {
  const segments = target.split('/')
  if (segments[0] !== 'app' || segments[1] !== 'components' || !segments[2]) return undefined
  return segments[2] === 'base' ? undefined : segments[2]
}

const rule: Rule.RuleModule = {
  meta: {
    type: 'problem',
    docs: {
      description:
        'Enforce barrel-free vertical module boundaries between `web/features/*`, shared platform features, and `app/components/base`.',
    },
    schema: [],
    messages: {
      deepFeatureImport:
        'Import "{{specifier}}" reaches into the internals of feature "{{feature}}". Import a root-level public entrypoint `@/features/{{feature}}/<file>` instead, or promote the needed module to the feature root.',
      platformImportsProduct:
        'Shared platform feature "{{current}}" must not import product feature "{{feature}}" ("{{specifier}}"). Invert the dependency through props, callbacks, or a platform-level contract.',
      baseImportsFeature:
        'Shared `app/components/base` must not import "{{specifier}}" from {{owner}}. Keep base components product-agnostic and inject feature behavior from the caller.',
    },
  },
  create(context) {
    const currentFile = toWebRelativePath(context.filename, context.cwd)
    if (!currentFile) return {}
    const currentFeature = getCurrentFeature(currentFile)
    const isPlatformFile =
      currentFeature !== undefined && SHARED_PLATFORM_FEATURES.has(currentFeature)
    const isBaseFile = isBaseComponentFile(currentFile)
    const isRouteFile = isAppRouteFile(currentFile)

    return createImportSourceVisitor((source) => {
      const target = resolveWebSpecifier(source.value, currentFile)
      if (!target) return

      if (isBaseFile) {
        const domain = getNonBaseComponentDomain(target)
        if (domain) {
          context.report({
            node: source.node,
            messageId: 'baseImportsFeature',
            data: { specifier: source.value, owner: `\`app/components/${domain}\`` },
          })
          return
        }
      }

      const featureTarget = parseFeatureTarget(target)
      if (!featureTarget) return
      const { feature, innerSegments } = featureTarget
      if (feature === currentFeature) return

      if (!SHARED_PLATFORM_FEATURES.has(feature)) {
        if (isPlatformFile) {
          context.report({
            node: source.node,
            messageId: 'platformImportsProduct',
            data: { specifier: source.value, current: currentFeature, feature },
          })
          return
        }
        if (isBaseFile) {
          context.report({
            node: source.node,
            messageId: 'baseImportsFeature',
            data: { specifier: source.value, owner: `product feature \`features/${feature}\`` },
          })
          return
        }
      }

      if (isRouteFile || innerSegments.length < 2) return
      const innerPath = `${feature}/${innerSegments.join('/')}`
      if (ALLOWED_DEEP_FEATURE_PREFIXES.some((prefix) => innerPath.startsWith(prefix))) return
      context.report({
        node: source.node,
        messageId: 'deepFeatureImport',
        data: { specifier: source.value, feature },
      })
    })
  },
}

export default rule
