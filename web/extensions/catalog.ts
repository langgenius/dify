export const DIFY_EXTENSION_IDS = [
  'education',
  'file-scan',
  'new-rag',
  'collaboration-demo',
  'custom-branding',
  'cloud-ops',
  'network-access',
  'log-export',
] as const
export type DifyExtensionId = (typeof DIFY_EXTENSION_IDS)[number]

export type ExtensionPackageMeta = {
  readonly id: DifyExtensionId
  readonly packageName: string
  /** Relative to repository root. */
  readonly packageDir: string
  /** Relative to repository root, if the extension owns dedicated i18n namespaces. */
  readonly localesDir?: string
  /** Route file relative to repository root, if the extension registers routes. */
  readonly routesFile?: string
  /** Query-policy file relative to repository root, kept UI-free to avoid consoleQuery cycles. */
  readonly policiesFile?: string
  /** URL query-state group file relative to repository root, kept UI-free for root QueryStateProvider. */
  readonly queryGroupsFile?: string
}

export const EXTENSION_PACKAGES: Record<DifyExtensionId, ExtensionPackageMeta> = {
  education: {
    id: 'education',
    packageName: '@dify-ext/education',
    packageDir: 'packages/extensions/education',
    localesDir: 'packages/extensions/education/locales',
    routesFile: 'packages/extensions/education/src/routes.ts',
  },
  'file-scan': {
    id: 'file-scan',
    packageName: '@dify-ext/file-scan',
    packageDir: 'packages/extensions/file-scan',
    localesDir: 'packages/extensions/file-scan/locales',
    policiesFile: 'packages/extensions/file-scan/src/policies.ts',
  },
  'new-rag': {
    id: 'new-rag',
    packageName: '@dify-ext/new-rag',
    packageDir: 'packages/extensions/new-rag',
    localesDir: 'packages/extensions/new-rag/locales',
    routesFile: 'packages/extensions/new-rag/src/routes-manifest.ts',
    policiesFile: 'packages/extensions/new-rag/src/policies.ts',
    queryGroupsFile: 'packages/extensions/new-rag/src/query-groups.ts',
  },
  'collaboration-demo': {
    id: 'collaboration-demo',
    packageName: '@dify-ext/collaboration-demo',
    packageDir: 'packages/extensions/collaboration-demo',
    localesDir: 'packages/extensions/collaboration-demo/locales',
    routesFile: 'packages/extensions/collaboration-demo/src/routes.ts',
  },
  'custom-branding': {
    id: 'custom-branding',
    packageName: '@dify-ext/custom-branding',
    packageDir: 'packages/extensions/custom-branding',
    localesDir: 'packages/extensions/custom-branding/locales',
  },
  'cloud-ops': {
    id: 'cloud-ops',
    packageName: '@dify-ext/cloud-ops',
    packageDir: 'packages/extensions/cloud-ops',
  },
  'network-access': {
    id: 'network-access',
    packageName: '@dify-ext/network-access',
    packageDir: 'packages/extensions/network-access',
  },
  'log-export': {
    id: 'log-export',
    packageName: '@dify-ext/log-export',
    packageDir: 'packages/extensions/log-export',
    routesFile: 'packages/extensions/log-export/src/routes.ts',
  },
}

const VALID_EXTENSION_IDS = new Set<string>(DIFY_EXTENSION_IDS)

/**
 * Resolves the enabled extension IDs from `DIFY_EXTENSIONS`:
 * - unset / `'all'`: enable all registered extensions (default during the in-repo transition)
 * - `'none'` / empty string: enable no extensions (pure core build)
 * - comma-separated list (e.g. `'file-scan'`, `'education,file-scan,new-rag'`): enable that exact subset
 */
export function resolveEnabledExtensionIds(raw?: string): readonly DifyExtensionId[] {
  if (raw === undefined) return DIFY_EXTENSION_IDS
  const trimmed = raw.trim()
  if (!trimmed || trimmed.toLowerCase() === 'none') return []
  if (trimmed.toLowerCase() === 'all') return DIFY_EXTENSION_IDS
  const ids = trimmed
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
  const invalid = ids.filter((id) => !VALID_EXTENSION_IDS.has(id))
  if (invalid.length > 0) {
    throw new Error(
      `Invalid DIFY_EXTENSIONS value(s): ${invalid.join(', ')}. Expected "all", "none", or a subset of: ${DIFY_EXTENSION_IDS.join(', ')}.`,
    )
  }
  return Array.from(new Set(ids)) as DifyExtensionId[]
}
