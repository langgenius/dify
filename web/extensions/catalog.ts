import fs from 'node:fs'
import path from 'node:path'

export type DifyExtensionId = string

export type ExtensionManifestField = {
  readonly id: string
  /** Relative to the extension package directory, e.g. `'locales'`. */
  readonly localesDir?: string
  /** Relative to the extension package directory, e.g. `'src/routes.ts'`. */
  readonly routesFile?: string
  /** Relative to the extension package directory, e.g. `'src/policies.ts'`. */
  readonly policiesFile?: string
  /** Relative to the extension package directory, e.g. `'src/query-groups.ts'`. */
  readonly queryGroupsFile?: string
  /** Relative to the extension package directory; defaults to `'src/index.ts'`. */
  readonly entryFile?: string
}

export type ExtensionPackageMeta = {
  readonly id: DifyExtensionId
  readonly packageName: string
  /** Absolute path to the extension package root directory. */
  readonly packageRoot: string
  /** Path to the extension package directory relative to repoRoot (POSIX slashes). */
  readonly packageDir: string
  /** Absolute path to the extension entry file. */
  readonly entryFile: string
  /** Absolute path to the extension locales directory, if declared. */
  readonly localesDir?: string
  /** Absolute path to the extension routes file, if declared. */
  readonly routesFile?: string
  /** Absolute path to the extension policies file, if declared. */
  readonly policiesFile?: string
  /** Absolute path to the extension query-groups file, if declared. */
  readonly queryGroupsFile?: string
}

function parseExtraRoots(raw?: string): string[] {
  if (!raw) return []
  return raw
    .split(',')
    .map((entry) => entry.trim())
    .filter(Boolean)
}

function isValidManifestField(value: unknown): value is ExtensionManifestField {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return false
  const record = value as Record<string, unknown>
  return typeof record.id === 'string' && record.id.trim().length > 0
}

/**
 * Discovers extension packages by reading the `"difyExtension"` manifest field from
 * `package.json` files under `<repoRoot>/packages/extensions/*` plus any extra roots
 * configured via `extraRoots` or `process.env.DIFY_EXTENSION_ROOTS`.
 *
 * Core never hardcodes extension IDs; adding or removing an extension package requires
 * zero edits to `web/extensions/catalog.ts`.
 */
export function discoverExtensionPackages(
  repoRoot: string,
  extraRoots: readonly string[] = parseExtraRoots(process.env.DIFY_EXTENSION_ROOTS),
): Record<DifyExtensionId, ExtensionPackageMeta> {
  const searchRoots = [
    path.join(repoRoot, 'packages/extensions'),
    ...extraRoots.map((root) => (path.isAbsolute(root) ? root : path.resolve(repoRoot, root))),
  ]
  const discovered: ExtensionPackageMeta[] = []
  const seenIds = new Set<string>()

  for (const rootDir of searchRoots) {
    if (!fs.existsSync(rootDir)) continue
    let entries: fs.Dirent[]
    try {
      entries = fs.readdirSync(rootDir, { withFileTypes: true })
    } catch {
      continue
    }
    for (const entry of entries) {
      if (!entry.isDirectory() && !entry.isSymbolicLink()) continue
      const packageRoot = path.join(rootDir, entry.name)
      const pkgJsonPath = path.join(packageRoot, 'package.json')
      if (!fs.existsSync(pkgJsonPath)) continue
      const pkgJson = JSON.parse(fs.readFileSync(pkgJsonPath, 'utf8')) as {
        name?: unknown
        difyExtension?: unknown
      }
      if (!isValidManifestField(pkgJson.difyExtension)) continue
      const manifest = pkgJson.difyExtension
      const id = manifest.id.trim()
      if (seenIds.has(id)) {
        throw new Error(`Duplicate extension id "${id}" discovered at ${pkgJsonPath}`)
      }
      seenIds.add(id)
      const packageName = typeof pkgJson.name === 'string' ? pkgJson.name : `@dify-ext/${id}`
      const packageDir = path.relative(repoRoot, packageRoot).replaceAll('\\', '/')
      discovered.push({
        id,
        packageName,
        packageRoot,
        packageDir,
        entryFile: path.resolve(packageRoot, manifest.entryFile ?? 'src/index.ts'),
        ...(manifest.localesDir
          ? { localesDir: path.resolve(packageRoot, manifest.localesDir) }
          : {}),
        ...(manifest.routesFile
          ? { routesFile: path.resolve(packageRoot, manifest.routesFile) }
          : {}),
        ...(manifest.policiesFile
          ? { policiesFile: path.resolve(packageRoot, manifest.policiesFile) }
          : {}),
        ...(manifest.queryGroupsFile
          ? { queryGroupsFile: path.resolve(packageRoot, manifest.queryGroupsFile) }
          : {}),
      })
    }
  }

  discovered.sort((a, b) => a.id.localeCompare(b.id))
  return Object.fromEntries(discovered.map((meta) => [meta.id, meta]))
}

/**
 * Resolves the enabled extension IDs from `DIFY_EXTENSIONS`:
 * - unset / `'all'`: enable all discovered extensions (default during the in-repo transition)
 * - `'none'` / empty string: enable no extensions (pure core build)
 * - comma-separated list (e.g. `'file-scan'`, `'education,file-scan'`): enable that exact subset
 */
export function resolveEnabledExtensionIds(
  raw: string | undefined,
  availablePackages: Readonly<Record<DifyExtensionId, ExtensionPackageMeta>>,
): readonly DifyExtensionId[] {
  const allIds = Object.keys(availablePackages)
  if (raw === undefined) return allIds
  const trimmed = raw.trim()
  if (!trimmed || trimmed.toLowerCase() === 'none') return []
  if (trimmed.toLowerCase() === 'all') return allIds
  const validIds = new Set(allIds)
  const ids = trimmed
    .split(',')
    .map((item) => item.trim())
    .filter(Boolean)
  const invalid = ids.filter((id) => !validIds.has(id))
  if (invalid.length > 0) {
    throw new Error(
      `Invalid DIFY_EXTENSIONS value(s): ${invalid.join(', ')}. Expected "all", "none", or a subset of: ${allIds.join(', ')}.`,
    )
  }
  return Array.from(new Set(ids))
}
