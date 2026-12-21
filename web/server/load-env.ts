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

function expandEnvValue(
  rawValue: string,
  targetEnv: NodeJS.ProcessEnv,
  fileEnv: Readonly<Record<string, string>>,
): string {
  return rawValue.replace(/\$\{([a-z_]\w*)\}/gi, (_match, name: string) => {
    return targetEnv[name] ?? fileEnv[name] ?? ''
  })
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

    for (const [key, rawValue] of Object.entries(merged)) {
      if (targetEnv[key] === undefined) {
        targetEnv[key] = expandEnvValue(rawValue, targetEnv, merged)
      }
    }
  }
}
