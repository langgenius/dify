import fs from 'node:fs'
import path from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'
import { parseEnv } from 'node:util'

export type LoadServerEnvOptions = {
  envDir?: string
  nodeEnv?: string
  targetEnv?: NodeJS.ProcessEnv
}

function resolveDefaultEnvDirs(): string[] {
  if (process.env.DIFY_WEB_ENV_DIR) {
    return [path.resolve(process.env.DIFY_WEB_ENV_DIR)]
  }

  const currentDir = path.dirname(fileURLToPath(import.meta.url))
  const normalizedParts = currentDir.split(path.sep)
  const distIndex = normalizedParts.lastIndexOf('dist')
  const packageRoot =
    distIndex > 0 && normalizedParts[distIndex + 1] === 'server'
      ? normalizedParts.slice(0, distIndex).join(path.sep) || path.sep
      : path.resolve(currentDir, '..')

  return [...new Set([process.cwd(), packageRoot])]
}

const ENV_EXPANSION_RE = /(?<!\\)\$(?:\{([a-z_]\w*)(?:(:-|-)(.*?))?\}|([a-z_]\w*))/gi

function expandMergedEnv(
  targetEnv: NodeJS.ProcessEnv,
  fileEnv: Readonly<Record<string, string>>,
): Record<string, string> {
  const expandedCache = new Map<string, string>()
  const resolving = new Set<string>()

  function resolveKey(key: string): string | undefined {
    if (targetEnv[key] !== undefined) return targetEnv[key]
    if (expandedCache.has(key)) return expandedCache.get(key)
    const raw = fileEnv[key]
    if (raw === undefined) return undefined
    if (resolving.has(key)) return raw

    resolving.add(key)
    const value = expandString(raw)
    resolving.delete(key)
    expandedCache.set(key, value)
    return value
  }

  function expandString(input: string): string {
    const replaced = input.replace(
      ENV_EXPANSION_RE,
      (_match, bracedName?: string, operator?: string, fallback?: string, bareName?: string) => {
        const varName = bracedName ?? bareName
        if (!varName) return ''
        const resolved = resolveKey(varName)
        if (operator === ':-') {
          return resolved !== undefined && resolved !== '' ? resolved : expandString(fallback ?? '')
        }
        if (operator === '-') {
          return resolved !== undefined ? resolved : expandString(fallback ?? '')
        }
        return resolved ?? ''
      },
    )
    return replaced.replaceAll('\\$', '$')
  }

  const result: Record<string, string> = {}
  for (const key of Object.keys(fileEnv)) {
    const val = resolveKey(key)
    if (val !== undefined) result[key] = val
  }
  return result
}

/**
 * Loads `.env*` files in standard Next.js / Vite precedence without overwriting
 * variables already present in `process.env`.
 */
export function loadServerEnvFiles(options: LoadServerEnvOptions = {}): void {
  const targetEnv = options.targetEnv ?? process.env
  const nodeEnv = options.nodeEnv ?? targetEnv.NODE_ENV ?? 'production'
  const envDirs = options.envDir ? [path.resolve(options.envDir)] : resolveDefaultEnvDirs()

  // Ordered lowest-to-highest priority within a directory so later files win in `merged`,
  // while pre-existing `targetEnv` keys always take top precedence.
  const fileNames = [
    '.env',
    `.env.${nodeEnv}`,
    ...(nodeEnv === 'test' ? [] : ['.env.local']),
    `.env.${nodeEnv}.local`,
  ]

  for (const dir of envDirs) {
    const merged: Record<string, string> = {}
    for (const fileName of fileNames) {
      const filePath = path.join(dir, fileName)
      if (!fs.existsSync(filePath)) continue
      Object.assign(merged, parseEnv(fs.readFileSync(filePath, 'utf8')))
    }

    const expanded = expandMergedEnv(targetEnv, merged)
    for (const [key, value] of Object.entries(expanded)) {
      if (targetEnv[key] === undefined) {
        targetEnv[key] = value
      }
    }
  }
}
